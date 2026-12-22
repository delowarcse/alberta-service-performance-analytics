import json
import sqlite3

import duckdb
import pandas as pd
import pytest
from conftest import project_dict

from serviceperf import warehouse
from serviceperf.config import ConfigError, SourceConfig, config_from_dict, load_config


@pytest.fixture
def built(project):
    cfg, _ = load_config(project)
    db = cfg.output_dir / "warehouse.duckdb"
    summary = warehouse.ingest(cfg, db, log=lambda m: None)
    con = duckdb.connect(str(db), read_only=True)
    yield cfg, con, summary
    con.close()


def test_ingest_builds_the_star(built, synth_dir):
    cfg, con, summary = built
    n = len(pd.read_csv(synth_dir / "sessions.csv"))
    assert summary["facts"]["sessions"] == n
    assert summary["sources"][0]["type_failures"] == {}
    tables = {r[0] for r in con.execute("SHOW TABLES").fetchall()}
    assert {
        "dim_date",
        "dim_device",
        "dim_service",
        "dim_arm",
        "fact_sessions",
        "fact_costs",
        "v_sessions",
        "v_costs",
        "src_sessions",
    } <= tables
    # Completions in the view equal completions in the source file.
    got = con.execute("SELECT sum(completed), sum(started) FROM v_sessions").fetchall()[0]
    raw = pd.read_csv(synth_dir / "sessions.csv")
    assert got == (raw["form_completed"].sum(), raw["form_started"].sum())


def test_conformed_dimension_and_not_recorded(built):
    _, con, _ = built
    services = [r[0] for r in con.execute("SELECT service FROM dim_service").fetchall()]
    assert services == ["ePermit renewal (fictional)"]  # shared by sessions and costs
    arms = [r[0] for r in con.execute("SELECT arm FROM dim_arm ORDER BY arm").fetchall()]
    assert arms == ["(not recorded)", "A", "B"]
    unmatched = con.execute(
        "SELECT count(*) FROM fact_sessions f LEFT JOIN dim_arm d USING (arm_key) "
        "WHERE d.arm IS NULL"
    ).fetchall()[0][0]
    assert unmatched == 0


def test_dim_date_fiscal_attributes(built):
    _, con, _ = built
    rows = dict(
        (str(d), (fy, fq, wk))
        for d, fy, fq, wk in con.execute(
            "SELECT date, fiscal_year, fiscal_quarter, is_weekend FROM dim_date "
            "WHERE date IN ('2025-09-30', '2025-10-01', '2025-10-04')"
        ).fetchall()
    )
    assert rows["2025-09-30"] == ("2025-26", "Q2", False)
    assert rows["2025-10-01"] == ("2025-26", "Q3", False)
    assert rows["2025-10-04"][2] is True


def test_fiscal_year_rolls_over_in_april():
    con = duckdb.connect()
    warehouse.build_dim_date(con, pd.Timestamp("2025-03-31"), pd.Timestamp("2025-04-01"), 4)
    got = con.execute("SELECT fiscal_year, fiscal_quarter FROM dim_date ORDER BY date").fetchall()
    assert got == [("2024-25", "Q4"), ("2025-26", "Q1")]
    warehouse.build_dim_date(con, pd.Timestamp("2025-03-31"), pd.Timestamp("2025-03-31"), 1)
    assert con.execute("SELECT fiscal_year, fiscal_quarter FROM dim_date").fetchall()[0] == (
        "2025",
        "Q1",
    )


def test_export_and_schema(built):
    cfg, _, _ = built
    out = cfg.output_dir / "export"
    assert (out / "fact_sessions.parquet").exists() and (out / "dim_date.csv").exists()
    schema = json.loads((out / "schema.json").read_text())
    assert {"from": "fact_sessions.device_key", "to": "dim_device.device_key"} in schema[
        "relationships"
    ]
    assert schema["tables"]["fact_costs"]["rows"] == 3
    assert pd.read_parquet(out / "dim_device.parquet").shape == (3, 2)


def _load(tmp_path, path, **kw):
    con = duckdb.connect()
    src = SourceConfig(name="t", path=path, **kw)
    return con, warehouse.load_source(con, src)


def test_csv_types_formats_and_failures(tmp_path):
    path = tmp_path / "t.csv"
    path.write_text(
        "id,day,n,flag,note\n1,05/03/2024,7,true, x \n2,31/02/2024,oops,false,\n3,,9,,y\n",
        encoding="utf-8",
    )
    con, res = _load(
        tmp_path,
        path,
        rename={"note": "comment"},
        types={"day": "date", "n": "int", "flag": "bool"},
        date_formats={"day": "%d/%m/%Y"},
    )
    assert res.type_failures == {"day": 1, "n": 1}
    rows = con.execute("SELECT day, n, flag, comment FROM src_t ORDER BY id").fetchall()
    assert str(rows[0][0]) == "2024-03-05" and rows[0][1] == 7 and rows[0][2] is True
    assert rows[0][3] == "x" and rows[1][3] is None  # trimmed, blank becomes missing
    assert rows[1][0] is None and rows[1][1] is None


def test_filter_and_other_formats(tmp_path):
    df = pd.DataFrame({"a": [1, 2, 3], "b": ["x", "y", "z"]})
    df.to_parquet(tmp_path / "t.parquet")
    _, res = _load(tmp_path, tmp_path / "t.parquet", filter="a >= 2")
    assert (res.rows_read, res.rows_loaded) == (3, 2)
    df.to_excel(tmp_path / "t.xlsx", index=False)
    con, res = _load(tmp_path, tmp_path / "t.xlsx", types={"a": "int"})
    assert con.execute("SELECT sum(a) FROM src_t").fetchall()[0][0] == 6
    with sqlite3.connect(tmp_path / "t.sqlite") as lite:
        df.to_sql("things", lite, index=False)
    _, res = _load(tmp_path, tmp_path / "t.sqlite", table="things")
    assert res.rows_loaded == 3
    db = duckdb.connect(str(tmp_path / "t.duckdb"))
    db.execute("CREATE TABLE things AS SELECT * FROM df")
    db.close()
    _, res = _load(tmp_path, tmp_path / "t.duckdb", table="things")
    assert res.rows_loaded == 3


@pytest.mark.parametrize(
    ("kw", "match"),
    [
        ({"rename": {"zzz": "y"}}, "columns to rename not found"),
        ({"types": {"zzz": "int"}}, "configured but not in the data"),
        ({"filter": "nope > 1"}, "could not apply the filter"),
    ],
)
def test_source_errors(tmp_path, kw, match):
    path = tmp_path / "t.csv"
    path.write_text("a,b\n1,2\n", encoding="utf-8")
    with pytest.raises(ConfigError, match=match):
        _load(tmp_path, path, **kw)


def test_database_errors(tmp_path):
    (tmp_path / "x.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ConfigError, match="unsupported file type"):
        _load(tmp_path, tmp_path / "x.json")
    with sqlite3.connect(tmp_path / "t.sqlite") as lite:
        lite.execute("CREATE TABLE a (x INTEGER)")
    with pytest.raises(ConfigError, match="set 'table'"):
        _load(tmp_path, tmp_path / "t.sqlite")
    with pytest.raises(ConfigError, match="cannot read table"):
        _load(tmp_path, tmp_path / "t.sqlite", table="missing")


def _star(tmp_path, synth_dir, mutate):
    raw = project_dict(synth_dir)
    mutate(raw)
    cfg = config_from_dict(raw, tmp_path)
    con = duckdb.connect()
    for s in cfg.sources:
        warehouse.load_source(con, s)
    return warehouse.build_star(con, cfg)


def test_star_errors(tmp_path, synth_dir):
    def untyped(raw):
        del raw["sources"][1]["types"]["month"]

    with pytest.raises(ConfigError, match="not a date"):
        _star(tmp_path, synth_dir, untyped)

    def bad_measure(raw):
        raw["facts"][0]["measures"]["started"] = "sum(nope)"

    with pytest.raises(ConfigError, match="measure could not be computed"):
        _star(tmp_path, synth_dir, bad_measure)

    def clash(raw):
        raw["facts"][0]["measures"]["month"] = "1"

    with pytest.raises(ConfigError, match="clash with date attributes"):
        _star(tmp_path, synth_dir, clash)

    def missing_dim(raw):
        raw["facts"][0]["dimensions"]["browser"] = "browser"

    with pytest.raises(ConfigError, match="dimension 'browser' uses column"):
        _star(tmp_path, synth_dir, missing_dim)


def test_read_only_connect_needs_a_warehouse(tmp_path):
    with pytest.raises(ConfigError, match="perf ingest"):
        warehouse.connect(tmp_path / "none.duckdb", read_only=True)
