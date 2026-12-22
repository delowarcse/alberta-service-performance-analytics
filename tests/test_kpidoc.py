"""The generated KPI dictionary and data model pages."""

from pathlib import Path

from serviceperf import cli, kpidoc
from serviceperf.config import KPI, load_config

ROOT = Path(__file__).resolve().parents[1]


def _kpi(**kw) -> KPI:
    base = dict(
        id="k",
        name="K",
        group="G",
        fact="f",
        expression="sum(x)",
        unit="percent",
        definition="d",
        formula="f",
        plain_language="p",
        data_source="s",
        owner="o",
    )
    return KPI(**{**base, **kw})


def test_shipped_docs_match_the_yaml():
    # The docs site publishes these two pages; regenerate them with
    # perf docs --config configs/demo.yaml --out docs when the YAML changes.
    cfg, kpis = load_config(ROOT / "configs" / "demo.yaml", check_files=False)
    label = "configs/demo.yaml"
    assert (ROOT / "docs" / "kpis.md").read_text(encoding="utf-8") == kpidoc.kpi_markdown(
        cfg, kpis, label
    )
    assert (ROOT / "docs" / "data-model.md").read_text(encoding="utf-8") == kpidoc.model_markdown(
        cfg, label
    )


def test_target_text():
    assert kpidoc.target_text(_kpi()) == "none"
    k = _kpi(target=0.9, target_tolerance=0.02, direction="higher_is_better")
    assert kpidoc.target_text(k) == "90.0% (near target within 2.0 points)"
    k = _kpi(unit="seconds", target=60, target_tolerance=10, direction="lower_is_better")
    assert kpidoc.target_text(k) == "60 seconds (near target within 10 seconds)"
    k = _kpi(unit="ratio", target=1.0, target_tolerance=0.1)
    assert kpidoc.target_text(k) == "1.00 (met within 0.10 either side)"
    assert kpidoc.target_text(_kpi(unit="count", target=5)) == "5"


def test_computed_as():
    assert kpidoc.computed_as(_kpi(where="a = 1")) == "`sum(x)` over `f`, where `a = 1`"
    k = _kpi(
        expression=None,
        numerator={"expression": "sum(cost)"},
        denominator={"expression": "sum(done)", "fact": "g", "where": "done > 0"},
    )
    assert kpidoc.computed_as(k) == (
        "numerator `sum(cost)` over `f`; denominator `sum(done)` over `g`, where `done > 0`"
    )


def test_pages_cover_every_kpi_and_fact():
    cfg, kpis = load_config(ROOT / "configs" / "demo.yaml", check_files=False)
    text = kpidoc.kpi_markdown(cfg, kpis, "demo.yaml")
    assert all(f"### {k.name}" in text for k in kpis.kpis)
    assert "the fiscal year starts in April" in text
    assert "until 30 days after a period ends" in text
    rows = kpidoc.table_rows(kpis)
    assert len(rows) == 17 and rows[0]["Better when"] == "neither"
    model = kpidoc.model_markdown(cfg, "demo.yaml")
    assert all(f"## fact_{f.name}" in model for f in cfg.facts)
    shared = "values in `fact_epermit_sessions`, `fact_epermit_survey`"
    assert f"| dim_version | version | {shared} |" in model


def test_table_cells_escape_pipes():
    assert kpidoc._table(["a"], [["x | y"]])[-1] == "| x \\| y |"


def test_perf_docs_writes_both_pages(project, tmp_path, capsys):
    out = tmp_path / "pages"
    assert cli.main(["docs", "--config", str(project), "--out", str(out)]) == 0
    assert sorted(p.name for p in out.iterdir()) == ["data-model.md", "kpis.md"]
    assert "wrote" in capsys.readouterr().out
    # Without --out the pages go next to the other outputs.
    assert cli.main(["docs", "--config", str(project)]) == 0
    cfg, _ = load_config(project, check_files=False)
    assert (cfg.output_dir / "kpis.md").exists()
