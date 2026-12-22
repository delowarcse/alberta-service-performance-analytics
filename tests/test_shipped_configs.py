"""The configs and sample that ship with the repository."""

import copy
import json
from pathlib import Path

import duckdb
import pytest
import yaml

from serviceperf import feedback, impact, metrics, quality, synth, warehouse
from serviceperf.config import config_from_dict, load_config, load_kpis

ROOT = Path(__file__).resolve().parents[1]
CONFIGS = ROOT / "configs"
SAMPLE = ROOT / "data" / "sample"


@pytest.mark.parametrize("name", ["demo", "full"])
def test_shipped_configs_load(name):
    cfg, kpis = load_config(CONFIGS / f"{name}.yaml", check_files=False)
    assert len(kpis.kpis) == 17
    assert {k.logic_model for k in kpis.kpis} == {"input", "activity", "output", "outcome"}
    assert all(k.target_note for k in kpis.kpis if k.target is not None)


def test_demo_and_full_differ_only_in_where_the_data_is():
    demo = yaml.safe_load((CONFIGS / "demo.yaml").read_text(encoding="utf-8"))
    full = yaml.safe_load((CONFIGS / "full.yaml").read_text(encoding="utf-8"))
    for raw in (demo, full):
        for key in ("project", "output_dir", "as_of"):
            raw.pop(key, None)
        for src in raw["sources"]:
            src["path"] = src["path"].replace("/sample/", "/raw/")
            src["description"] = src["description"].replace(" (5% random sample)", "")
    assert demo == full


def test_bundled_sample_has_provenance():
    for key in ("calgary_311_requests", "calgary_311_calls", "alis_web_traffic"):
        prov = json.loads((SAMPLE / f"{key}.provenance.json").read_text(encoding="utf-8"))
        assert prov["licence"].startswith("Open Government Licence")
        assert prov["downloaded_utc"].startswith("2026-12-22")
        assert (SAMPLE / f"{key}.parquet").exists()
    prov = json.loads((SAMPLE / "calgary_311_requests.provenance.json").read_text("utf-8"))
    assert prov["sample"]["fraction"] == 0.05 and prov["sample"]["sample_weight"] == 20.0


def test_templates_are_valid(tmp_path):
    templates = ROOT / "src" / "serviceperf" / "templates"
    kpis = load_kpis(templates / "kpis.yaml")
    assert {k.id for k in kpis.kpis} == {
        "volume", "completion_rate", "median_wait_days", "satisfaction", "cost_per_transaction"
    }  # fmt: skip
    for name in ("kpis.yaml", "project.yaml"):
        (tmp_path / name).write_text((templates / name).read_text("utf-8"), "utf-8")
    cfg, _ = load_config(tmp_path / "project.yaml", check_files=False)
    assert [f.name for f in cfg.facts] == ["transactions", "costs"]


def test_demo_runs_on_the_bundled_sample(tmp_path):
    epermit = tmp_path / "epermit"
    synth.write(epermit, synth.SynthConfig(start="2025-06-01", end="2025-12-31"))
    raw = yaml.safe_load((CONFIGS / "demo.yaml").read_text(encoding="utf-8"))
    raw = copy.deepcopy(raw)
    raw["output_dir"] = str(tmp_path / "out")
    for src in raw["sources"]:
        if src["name"].startswith("epermit_"):
            src["path"] = str(epermit / Path(src["path"]).name)
    raw["feedback"]["truth"] = str(epermit / "feedback_truth.csv")
    raw["impact"][0]["simulation"] = {"truth_file": str(epermit / "truth.json"), "runs": 10}
    cfg = config_from_dict(raw, CONFIGS)
    kpis = load_kpis(cfg.kpi_file)
    db = cfg.output_dir / "warehouse.duckdb"
    warehouse.ingest(cfg, db, log=lambda m: None)
    con = duckdb.connect(str(db), read_only=True)
    try:
        rep = quality.run_checks(con, cfg)
        assert rep["status"] == "warn"  # known, tolerated defects in the real data
        failed = [c for c in rep["checks"] if c["status"] == "fail"]
        assert failed == []
        results = {r.kpi.id: r for r in metrics.compute_all(con, cfg, kpis, log=lambda m: None)}
        impacts = [impact.run(con, cfg, kpis, imp) for imp in cfg.impact]
        themes = feedback.run(con, cfg.feedback, seed=cfg.seed, log=lambda m: None).summary
    finally:
        con.close()
    assert results["requests_closed_30d"].latest["period_label"] == "October 2026"
    assert results["answer_rate"].latest["period_label"] == "November 2026"
    assert results["alis_sessions"].latest["period_label"] == "Q2 2026-27"
    assert results["epermit_cost_per_completion"].latest["period_label"] == "December 2025"
    assert 0.8 < results["requests_closed_30d"].latest["value"] < 0.95
    its = impacts[0]["methods"]["interrupted time series"]
    assert (its["periods_before"], its["periods_after"]) == (13, 13)
    assert impacts[0]["methods"]["A/B test"]["sample_ratio_ok"]
    assert "the true effect is known" in impacts[0]["narrative"]
    assert themes["n_themes"] == 7 and themes["evaluation"]["adjusted_rand_index"] > 0.9
    assert themes["groups"]["p_value"] < 0.001
