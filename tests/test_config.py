import copy

import pytest
import yaml
from conftest import KPIS, project_dict

from serviceperf.config import ConfigError, KPIDictionary, config_from_dict, load_config


def test_load_config_resolves_paths(project):
    cfg, kpis = load_config(project)
    assert cfg.output_dir == (project.parent / "out").resolve()
    assert cfg.kpi_file.name == "kpis.yaml"
    assert [k.id for k in kpis.kpis] == ["sessions", "completion_rate", "cost_per_completion"]
    assert kpis.get("completion_rate").is_ratio
    assert kpis.get("cost_per_completion").facts_used() == {"costs", "sessions"}


def test_errors_name_the_entry(tmp_path, synth_dir):
    raw = project_dict(synth_dir)
    raw["sources"][0]["chekcs"] = {}
    del raw["facts"][1]["date"]
    with pytest.raises(ConfigError) as err:
        config_from_dict(raw, tmp_path, label="Config x.yaml")
    msg = str(err.value)
    assert "sources[sessions].chekcs: unknown setting" in msg
    assert "facts[costs].date: required setting is missing" in msg


def test_kpi_needs_exactly_one_form():
    kpi = copy.deepcopy(KPIS["kpis"][1])
    kpi["expression"] = "count(*)"
    with pytest.raises(ValueError, match="not both"):
        KPIDictionary.model_validate({"kpis": [kpi]})
    kpi = copy.deepcopy(KPIS["kpis"][1])
    del kpi["denominator"]
    with pytest.raises(ValueError, match="both numerator and denominator"):
        KPIDictionary.model_validate({"kpis": [kpi]})


def test_duplicate_kpi_ids():
    with pytest.raises(ValueError, match="repeated"):
        KPIDictionary.model_validate({"kpis": [KPIS["kpis"][0], KPIS["kpis"][0]]})


def _write(tmp_path, raw, kpis):
    (tmp_path / "kpis.yaml").write_text(yaml.safe_dump(kpis), encoding="utf-8")
    path = tmp_path / "p.yaml"
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    return path


def test_consistency_checks(tmp_path, synth_dir):
    kpis = copy.deepcopy(KPIS)
    kpis["kpis"][0]["fact"] = "visits"
    kpis["kpis"][1]["dimensions"] = ["browser"]
    kpis["kpis"][2]["dimensions"] = ["device"]  # costs has no device
    kpis["kpis"][2]["frequency"] = "day"  # costs are monthly
    raw = project_dict(synth_dir)
    raw["impact"] = [
        {"name": "a", "kpi": "nope", "release_date": "2025-10-01"},
        {"name": "b", "kpi": "sessions", "release_date": "2025-10-01"},
        {
            "name": "c",
            "kpi": "cost_per_completion",
            "release_date": "2025-10-01",
            "experiment": {
                "arm_column": "arm",
                "control": "A",
                "treatment": "B",
                "start": "2025-09-02",
                "end": "2025-09-30",
            },
        },
    ]
    with pytest.raises(ConfigError) as err:
        load_config(_write(tmp_path, raw, kpis))
    msg = str(err.value)
    assert "uses fact 'visits'" in msg
    assert "dimensions ['browser']" in msg
    assert "fact 'costs' does not have" in msg
    assert "holds one row per month" in msg
    assert "KPI 'nope', which is not in the KPI file" in msg
    assert "needs a ratio KPI" in msg
    assert "'cost_per_completion' is in 'currency'" in msg


def test_missing_source_file(tmp_path, synth_dir):
    raw = project_dict(synth_dir)
    raw["sources"][1]["path"] = "missing.csv"
    path = _write(tmp_path, raw, KPIS)
    with pytest.raises(ConfigError, match="perf download"):
        load_config(path)
    cfg, _ = load_config(path, check_files=False)
    assert cfg.sources[1].path == (tmp_path / "missing.csv").resolve()


def test_reference_errors(tmp_path, synth_dir):
    raw = project_dict(synth_dir)
    raw["facts"][0]["source"] = "nope"
    with pytest.raises(ConfigError, match="source 'nope', which is not defined"):
        config_from_dict(raw, tmp_path)
    raw = project_dict(synth_dir)
    raw["sources"][1]["name"] = "sessions"
    with pytest.raises(ConfigError, match="source names must be unique"):
        config_from_dict(raw, tmp_path)


def test_bad_yaml(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("project: [unclosed", encoding="utf-8")
    with pytest.raises(ConfigError, match="not valid YAML"):
        load_config(bad)
    bad.write_text("- a\n- b\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="not a list"):
        load_config(bad)
    with pytest.raises(ConfigError, match="File not found"):
        load_config(tmp_path / "none.yaml")
