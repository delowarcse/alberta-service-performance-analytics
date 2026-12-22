import datetime as dt
import json
from dataclasses import asdict

import duckdb
import pytest

from serviceperf import quality, warehouse
from serviceperf.config import ConfigError, config_from_dict, load_config


@pytest.fixture
def report(project):
    cfg, _ = load_config(project)
    db = cfg.output_dir / "warehouse.duckdb"
    warehouse.ingest(cfg, db, log=lambda m: None)
    con = duckdb.connect(str(db), read_only=True)
    yield cfg, quality.run_checks(con, cfg)
    con.close()


def test_clean_synthetic_data_passes(report):
    cfg, rep = report
    sessions = next(s for s in rep["sources"] if s["source"] == "sessions")
    assert sessions["status"] == "pass" and sessions["rules_failed"] == 0
    assert sessions["freshness"] == "pass"  # data ends on the as-of date
    labels = {(c["column"], c["rule"]) for c in rep["checks"]}
    assert ("session_id", "unique") in labels and ("device", "allowed values") in labels
    filled = {
        c["column"]: c["filled_share"] for c in rep["completeness"] if c["source"] == "sessions"
    }
    assert filled["session_id"] == 1.0 and 0 < filled["experiment_arm"] < 1


def test_write_and_load(report, tmp_path):
    _, rep = report
    paths = quality.write_report(rep, tmp_path)
    assert [p.name for p in paths][0] == "quality.json"
    assert quality.load_report(tmp_path)["status"] == rep["status"]
    assert quality.load_report(tmp_path / "none") is None


def _run(tmp_path, csv_text, checks, types=None, freshness=None, as_of="2025-01-10", rules=()):
    path = tmp_path / "t.csv"
    path.write_text(csv_text, encoding="utf-8")
    raw = {
        "project": "t",
        "output_dir": "out",
        "kpi_file": "k.yaml",
        "as_of": as_of,
        "sources": [
            {
                "name": "t",
                "path": str(path),
                "types": types or {},
                "checks": checks,
                "rules": list(rules),
                **({"freshness": freshness} if freshness else {}),
            }
        ],
        "facts": [],
    }
    cfg = config_from_dict(raw, tmp_path)
    con = duckdb.connect()
    res = warehouse.load_source(con, cfg.sources[0])
    con.execute("CREATE TABLE meta_load (summary VARCHAR)")
    con.execute("INSERT INTO meta_load VALUES (?)", [json.dumps({"sources": [asdict(res)]})])
    return quality.run_checks(con, cfg)


CSV = (
    "id,opened,closed,kind,n\n"
    "1,2025-01-01,2025-01-03,a,1\n"
    "2,2025-01-05,2025-01-04,b,2\n"
    "2,2025-01-20,,c,x\n"
    ",2025-01-06,2025-01-07,a,-1\n"
)


def test_failures_tolerance_and_types(tmp_path):
    rep = _run(
        tmp_path,
        CSV,
        checks={
            "id": {"nullable": False, "unique": True},
            "kind": {"isin": ["a", "b"], "tolerance": 0.3},
            "n": {"min": 0},
            "opened": {"not_in_future": True},
            "closed": {"not_before": "opened"},
        },
        types={"opened": "date", "closed": "date", "n": "int"},
        freshness={"date_column": "opened", "max_age_days": 30},
    )
    got = {(c["column"], c["rule"]): (c["failures"], c["status"]) for c in rep["checks"]}
    assert got[("id", "not null")] == (1, "fail")
    assert got[("id", "unique")] == (2, "fail")  # both rows sharing the value
    assert got[("kind", "allowed values")] == (1, "warn")  # 1 of 4 is within 30%
    assert got[("n", "minimum")] == (1, "fail")
    assert got[("n", "type")] == (1, "fail")  # "x" is not a number
    assert got[("opened", "not in future")] == (1, "fail")  # Jan 20 is after Jan 10
    assert got[("closed", "not before opened")] == (1, "fail")
    assert rep["status"] == "fail"
    fresh = rep["freshness"][0]
    assert fresh["latest"] == "2025-01-20" and fresh["age_days"] == -10


def test_stale_source(tmp_path):
    rep = _run(
        tmp_path,
        CSV,
        checks={},
        types={"opened": "date"},
        freshness={"date_column": "opened", "max_age_days": 3},
        as_of="2025-02-01",
    )
    assert rep["freshness"][0]["status"] == "fail" and rep["sources"][0]["status"] == "fail"


def test_bad_check_configs(tmp_path):
    with pytest.raises(ConfigError, match="needs a date"):
        _run(tmp_path, CSV, checks={"opened": {"min": 3}}, types={"opened": "date"})
    with pytest.raises(ConfigError, match="needs a date column"):
        _run(tmp_path, CSV, checks={"kind": {"not_in_future": True}})
    with pytest.raises(ConfigError, match="not in the data"):
        _run(tmp_path, CSV, checks={"closed": {"not_before": "nope"}})


def test_date_bound(tmp_path):
    rep = _run(
        tmp_path, CSV, checks={"opened": {"min": dt.date(2025, 1, 2)}}, types={"opened": "date"}
    )
    assert rep["checks"][0]["failures"] == 1


def test_row_rules(tmp_path):
    rules = [
        {"name": "closed after opened", "sql": "closed >= opened", "tolerance": 0.3},
        {"name": "positive", "sql": "n > 0", "description": "n is positive"},
        {"name": "unique id", "sql": "count(*) OVER (PARTITION BY id) = 1"},
    ]
    types = {"opened": "date", "closed": "date", "n": "int"}
    rep = _run(tmp_path, CSV, checks={}, types=types, rules=rules)
    got = {c["rule"]: (c["failures"], c["status"], c["description"]) for c in rep["checks"]}
    # Row 3 has no closed date, so it is not counted against the rule.
    assert got["closed after opened"] == (1, "warn", "closed >= opened")
    assert got["positive"][:2] == (1, "fail") and got["positive"][2] == "n is positive"
    assert got["unique id"][0] == 2
    with pytest.raises(ConfigError, match="rule 'bad' failed to run"):
        _run(tmp_path, CSV, checks={}, rules=[{"name": "bad", "sql": "nope > 1"}])
