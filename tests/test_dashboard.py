import base64
import json
import math
import os
from pathlib import Path

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from serviceperf import cli
from serviceperf.config import KPI
from serviceperf.dashboard import app, charts, data, theme
from tests.conftest import everything_dict, write_project

ROOT = Path(__file__).resolve().parents[1]
PAGES = ["overview", "trends", "drill_down", "release_impact", "feedback", "data_quality"]


def _kpi(**kw) -> KPI:
    base = {
        "id": "k",
        "name": "Answer rate",
        "group": "g",
        "fact": "f",
        "expression": "sum(x)",
        "unit": "percent",
        "direction": "higher_is_better",
        "definition": "d",
        "formula": "f",
        "plain_language": "p",
        "data_source": "s",
        "owner": "o",
    }
    return KPI(**{**base, **kw})


@pytest.fixture(scope="module")
def finished(tmp_path_factory, synth_dir) -> Path:
    """A full run of the test project, as perf run leaves it for the dashboard."""
    path = write_project(tmp_path_factory.mktemp("dash"), everything_dict(synth_dir))
    assert cli.run_all(path, log=lambda *a, **k: None) == 0
    return path


@pytest.fixture(scope="module")
def outputs(finished) -> data.Outputs:
    return data.load(finished)


# --------------------------------------------------------------------------
# Numbers as text
# --------------------------------------------------------------------------


def test_compact_values_follow_the_stat_tile_rule():
    count = _kpi(unit="count")
    assert charts.compact(count, 1284) == "1,284"
    assert charts.compact(count, 36120) == "36.1K"
    assert charts.compact(count, 907512) == "908K"
    assert charts.compact(count, 4_210_000) == "4.21M"
    assert charts.compact(_kpi(unit="currency"), 4_210_000) == "$4.21M"
    assert charts.compact(_kpi(), 0.8823) == "88.2%"
    assert charts.compact(count, float("nan")) == "n/a"


def test_delta_knows_which_way_is_better():
    rate = _kpi()
    assert charts.delta(rate, 0.882, 0.877) == ("+0.5 pts", "better")
    assert charts.delta(_kpi(direction="lower_is_better"), 0.882, 0.877) == ("+0.5 pts", "worse")
    assert charts.delta(rate, 0.8821, 0.8822) == ("no change", "same")
    assert charts.delta(_kpi(unit="count", direction="neutral"), 98, 100) == ("-2.0%", "neutral")
    # A count that starts from zero has no relative change, so it shows the amount.
    assert charts.delta(_kpi(unit="count"), 5, 0) == ("+5", "better")
    secs = _kpi(unit="seconds", direction="lower_is_better")
    assert charts.delta(secs, 93, 15) == ("+78 seconds", "worse")
    assert charts.delta(rate, 0.5, None) is None
    assert charts.delta(rate, math.nan, 0.5) is None


def test_short_labels_and_axis_formats():
    assert charts.short_label("September 2026") == "Sep 2026"
    assert charts.short_label("Q2 2026-27") == "Q2 2026-27"
    assert charts.d3_format(_kpi()) == ".1~%"
    assert charts.d3_format(_kpi(unit="currency")) == "$,.2~f"
    assert charts.value_axis(_kpi(unit="count")).to_dict()["labelExpr"] == charts.COMPACT_AXIS


# --------------------------------------------------------------------------
# Cards and HTML pieces
# --------------------------------------------------------------------------


def _svg(img: str) -> str:
    """The SVG inside an <img> data URI."""
    data = img.split("base64,", 1)[1].split('"', 1)[0]
    return base64.b64decode(data).decode("utf-8")


def test_sparkline_ends_in_the_accent_and_skips_gaps():
    pal = theme.LIGHT
    svg = charts.sparkline_svg([1, 2, float("nan"), 3], pal)
    points = svg.split('points="')[1].split('"')[0]
    assert len(points.split()) == 3  # the missing value is dropped, not drawn as zero
    assert f'fill="{pal.accent}"' in svg and 'xmlns="http://www.w3.org/2000/svg"' in svg
    img = charts.sparkline([1, 2, 3], pal, label="Trend <x>")
    # st.html strips inline SVG, so the sparkline travels as an image.
    assert img.startswith('<img src="data:image/svg+xml;base64,') and 'alt="Trend &lt;x&gt;"' in img
    assert _svg(img) == charts.sparkline_svg([1, 2, 3], pal)
    assert charts.sparkline([1], pal) == ""


def test_kpi_card_escapes_names_and_shows_the_delta(outputs):
    pal = theme.DARK
    s = outputs.summary_of("completion_rate")
    kpi = outputs.kpi("completion_rate").model_copy(update={"name": "Rate <b>"})
    series = outputs.series("completion_rate")
    card = charts.kpi_card(s, kpi, series.loc[series["reportable"], "value"], pal)
    assert "Rate &lt;b&gt;" in card and "<b>" not in card
    assert charts.fmt_value(kpi, s["latest"]["value"]) in card
    assert "vs " in card and "(65.0%)" in card  # the delta's period and the target
    assert 'alt="Rate &lt;b&gt;, last' in card  # the sparkline, named for screen readers
    empty = charts.kpi_card({"latest": None}, kpi, pd.Series(dtype=float), pal)
    assert "No complete period yet" in empty


def test_status_counts_and_the_overview_sentence(outputs):
    counts = charts.status_counts(outputs.summary)
    assert sum(counts.values()) == len(outputs.summary) == 3
    text = charts.overview_sentence(outputs.summary, outputs.kpis)
    assert text.startswith("1 of the 3 KPIs has a target.")
    table = charts.overview_table(outputs.summary, outputs.kpis)
    assert list(table["KPI"]) == ["Sessions", "Completion rate", "Cost per completion"]
    no_target = [s for s in outputs.summary if s["id"] == "sessions"]
    assert charts.overview_sentence(no_target, outputs.kpis).startswith("No KPI has a target")


def test_overview_names_the_kpis_short_of_target():
    kpi = _kpi(id="answer_rate", target=0.9)

    class Kpis:
        def get(self, _):
            return kpi

    summary = [{"id": "answer_rate", "latest": {"status": "not met", "value": 0.838}}]
    text = charts.overview_sentence(summary, Kpis())
    assert "Short of target: Answer rate (83.8% against 90.0%)." in text


def test_status_badges_pair_every_color_with_an_icon_and_a_label():
    pal = theme.LIGHT
    for status, (role, glyph, label) in theme.KPI_STATUS.items():
        badge = charts.status_badge(status, pal)
        assert label in badge and 'alt=""' in badge  # the icon is decoration beside its label
        if role:
            assert theme.STATUS[role] in _svg(badge)
            assert _svg(badge) == charts.status_icon_svg(role, glyph, pal)
    # The warning disc carries a near-black glyph; white would not read on yellow.
    assert "#0b0b0b" in charts.status_icon_svg("warning", "alert", pal)
    assert "#ffffff" in charts.status_icon_svg("critical", "cross", pal)
    assert "Within tolerance" in charts.status_badge("warn", pal, kind="quality")


def test_meters_clamp_and_label_each_share():
    html = charts.meters([("a.b", 0.934), ("c.d", 1.4)], theme.LIGHT)
    assert "93.4%" in html and "width:100.0%" in html and theme.LIGHT.track in html


def test_check_list_describes_each_problem():
    check = {
        "source": "s",
        "column": "c",
        "rule": "not null",
        "description": "c is filled in",
        "rows": 1000,
        "failures": 66,
        "tolerance": 0.1,
        "failure_rate": 0.066,
        "status": "warn",
    }
    html = charts.check_list([check], theme.LIGHT)
    assert "66 of 1,000 rows (6.6%; tolerance 10.0%)" in html and "[s.c]" in html
    # A row rule has no column to name.
    html = charts.check_list([{**check, "column": "(row rule)"}], theme.LIGHT)
    assert "[s]" in html and "row rule" not in html


# --------------------------------------------------------------------------
# Charts
# --------------------------------------------------------------------------


def test_trend_chart_marks_provisional_periods_and_the_target(outputs):
    kpi = outputs.kpi("completion_rate")
    series = outputs.series("completion_rate").copy()
    series.loc[series.index[-1], ["reportable", "complete"]] = [False, True]
    frame = charts.trend_frame(series, kpi)
    assert frame["kind"].iloc[-1].startswith("Provisional")
    spec = charts.trend_chart(series, kpi, theme.LIGHT).to_dict()
    text = json.dumps(spec)
    assert "Target 65.0%" in text and '"strokeDash": [4, 4]' in text
    assert spec["config"]["background"] == theme.LIGHT.surface
    table = charts.trend_table(series, kpi)
    assert table["Reported"].iloc[-1] == "provisional"


def test_drill_down_leaves_out_rates_on_few_cases(outputs):
    d, label, dropped = charts.latest_by_member(outputs.dimensions, "completion_rate", "device")
    assert label is not None and len(d) == 3 and dropped == 0
    assert list(d["value"]) == sorted(d["value"], reverse=True)
    few, _, dropped = charts.latest_by_member(
        outputs.dimensions, "completion_rate", "device", min_denominator=10**9
    )
    assert few.empty and dropped == 3
    kpi = outputs.kpi("completion_rate")
    assert charts.drill_sentence(few, kpi, "device", label, 3).startswith("No device")
    text = charts.drill_sentence(d, kpi, "device", label, 1)
    low, high = (charts.fmt_value(kpi, v) for v in (d["value"].min(), d["value"].max()))
    assert f"completion rate ranged from {low} ({d['member'].iloc[-1]}) to {high}" in text
    assert "across 3 values of device" in text and "1 with fewer than 30 cases is left out" in text
    charts.ranked_bars(d, kpi, theme.LIGHT).to_dict()
    charts.member_trends(outputs.dimensions, kpi, "device", list(d["member"]), theme.DARK).to_dict()
    nothing = charts.latest_by_member(outputs.dimensions, "completion_rate", "nope")
    assert nothing[1] is None


def test_ties_are_ordered_by_volume_and_described_once():
    rate = _kpi(name="Share of calls answered")
    d = pd.DataFrame(
        {
            "member": ["a", "b", "c", "d"],
            "value": [1.0, 1.0, 0.5, 0.0],
            "denominator": [40.0, 900.0, 50.0, 60.0],
        }
    )
    assert list(charts.order_members(d, ascending=False)["member"]) == ["b", "a", "c", "d"]
    assert list(charts.order_members(d, ascending=True)["member"]) == ["d", "c", "b", "a"]
    text = charts.drill_sentence(charts.order_members(d, False), rate, "agency", "May 2026", 0)
    assert text == (
        "In May 2026, share of calls answered ranged from 0.0% (d) to 100.0% (2 of them) "
        "across 4 values of agency."
    )
    same = d.assign(value=0.5)
    assert "was 50.0% for all 4 values" in charts.drill_sentence(same, rate, "agency", "May", 0)
    one = charts.drill_sentence(d.head(1), rate, "agency", "May", 0)
    assert one.endswith("for a, the only agency with enough cases to rank.")
    assert charts.worst_first(rate) is True
    assert charts.worst_first(_kpi(direction="lower_is_better")) is False
    assert charts.worst_first(_kpi(direction="neutral")) is None
    assert charts._lead("ePermit sessions") == "ePermit sessions"
    assert charts._lead("ALIS sessions") == "ALIS sessions"


def test_impact_charts_and_tables(outputs):
    imp, series = outputs.impacts[0], outputs.impact_series[0]
    assert charts.impact_scale("percent") == (100.0, "points")
    assert charts.impact_scale("minutes") == (1.0, "minutes")
    frame = charts.forest_frame(imp)
    assert list(frame["method"]) == ["Interrupted time series", "Before and after"]
    its = imp["methods"]["interrupted time series"]
    assert frame["estimate"].iloc[0] == pytest.approx(its["estimate"] * 100)
    spec = json.dumps(charts.forest_chart(imp, theme.LIGHT).to_dict())
    assert "No change 0" in spec and "True effect" not in spec
    known = {**imp, "true_effect": 0.06}
    assert "True effect +6.0" in json.dumps(charts.forest_chart(known, theme.LIGHT).to_dict())
    its_spec = json.dumps(charts.its_chart(series, imp, theme.DARK).to_dict())
    assert "Release Oct 1, 2025" in its_spec and "Left out" in its_spec
    # The test project fits its time series on days, and every label says so.
    assert charts.its_step(imp) == "day"
    assert "by day" in its_spec and "Observed, each day" in charts.its_legend(theme.DARK, "day")
    assert "Interval contains the true effect" not in charts.method_table(imp).columns
    assert list(charts.method_table(known).columns)[-1] == "Interval contains the true effect"
    sim = charts.simulation_table(imp)
    assert list(sim["Method"]) == ["Interrupted time series", "Before and after"]
    assert charts.simulation_table({**imp, "simulation": None}) is None


def test_feedback_charts_and_tables(outputs):
    fb = outputs.feedback
    charts.theme_bars(fb, theme.LIGHT).to_dict()
    spec = charts.dumbbell(fb, theme.LIGHT).to_dict()
    assert theme.LIGHT.series[0] in json.dumps(spec) and theme.LIGHT.series[1] in json.dumps(spec)
    table = charts.group_table(fb)
    first, second = fb["groups"]["order"]
    assert list(table.columns)[1:3] == [f"Share, {first}", f"Share, {second}"]
    assert len(table) == fb["n_themes"]
    charts.monthly_themes(outputs.feedback_monthly, fb, theme.DARK).to_dict()


# --------------------------------------------------------------------------
# Loading, theme and the app
# --------------------------------------------------------------------------


def test_theme_names_prefer_the_summarizer(outputs):
    fb = json.loads(json.dumps(outputs.feedback))
    first = fb["themes"][0]
    assert charts.theme_names(fb)[first["theme"]] == first["label"]
    first["name"] = "quick and easy"
    assert charts.theme_frame(fb)["label"].iloc[0] == "quick and easy"
    assert "quick and easy" in set(charts.group_frame(fb)["label"].astype(str))
    spec = json.dumps(charts.monthly_themes(outputs.feedback_monthly, fb, theme.LIGHT).to_dict())
    assert "quick and easy" in spec


def test_page_wording_helpers():
    with_target = [_kpi(target=0.9, target_note="Illustrative service standard")]
    assert "The targets are illustrative" in app._illustrative(with_target)
    assert "Some targets" in app._illustrative([*with_target, _kpi(target=0.5)])
    assert app._illustrative([_kpi(target=0.5)]) == ""
    assert "written by claude-opus-5-5" in app._naming({"used": True, "model": "claude-opus-5-5"})
    assert "see the docs" in app._naming({"used": False, "reason": "off (summarizer: none)"})
    assert "(no key)" in app._naming({"used": False, "reason": "no key"})
    q = {"status": "fail", "freshness": [{"source": "s", "status": "fail"}]}
    text = app._quality_sentence(q, {"pass": 3, "warn": 0, "fail": 1})
    assert text.startswith("Of 4 checks, 3 passed") and "Out of date: s." in text
    assert "should not be published" in text


def test_load_reads_every_output(finished, outputs):
    assert [s["id"] for s in outputs.summary] == [
        "sessions",
        "completion_rate",
        "cost_per_completion",
    ]
    assert outputs.drill_downs() == {"sessions": ["device"], "completion_rate": ["device"]}
    assert list(outputs.groups()) == ["Online service"]
    assert outputs.quality["status"] in ("pass", "warn")
    assert outputs.last_run["command"] == "run"
    # A new run changes the stamp, which is what makes the dashboard reload.
    before = data.stamp(finished)
    log = outputs.cfg.output_dir / "run_log.jsonl"
    os.utime(log, (before + 60, before + 60))
    assert data.stamp(finished) == before + 60


def test_the_shipped_streamlit_config_matches_the_palette():
    shipped = (ROOT / ".streamlit" / "config.toml").read_text(encoding="utf-8")
    assert shipped.replace("\r\n", "\n") == theme.config_toml()
    assert "[browser]\ngatherUsageStats = false" in theme.config_toml()
    assert f'[theme.dark]\nprimaryColor = "{theme.DARK.accent}"' in theme.config_toml()
    assert "--theme.light.primaryColor=#257de0" in theme.cli_flags()
    assert theme.palette("dark") is theme.DARK and theme.palette(None) is theme.LIGHT


def test_config_path_and_markdown_escaping(tmp_path, monkeypatch):
    assert app.config_path(["--config", "x.yaml"]) == Path("x.yaml")
    monkeypatch.chdir(tmp_path)
    with pytest.raises(FileNotFoundError):
        app.config_path([])
    (tmp_path / "project.yaml").write_text("", encoding="utf-8")
    assert app.config_path([]) == Path("project.yaml")
    assert app._md("$6.88 and $7.10 *each*") == "\\$6.88 and \\$7.10 \\*each\\*"


def _page(name: str, config: str) -> None:
    from pathlib import Path

    from serviceperf.dashboard import app

    app._PATH = Path(config)
    getattr(app, name)()


@pytest.mark.parametrize("name", [*PAGES, "dictionary"])
def test_every_page_renders(finished, name):
    at = AppTest.from_function(_page, args=(name, str(finished)), default_timeout=120)
    at.run()
    assert not at.exception, [e.message for e in at.exception]
    assert at.title


def test_the_app_starts_from_its_entry_point(finished):
    at = AppTest.from_function(_main, args=(str(finished),), default_timeout=120)
    at.run()
    assert not at.exception, [e.message for e in at.exception]
    assert at.title[0].value == "test"


def _main(config: str) -> None:
    from serviceperf.dashboard import app

    app.main(config)


def test_the_app_explains_missing_results(tmp_path, synth_dir):
    path = write_project(tmp_path, everything_dict(synth_dir))
    at = AppTest.from_function(_main, args=(str(path),), default_timeout=60)
    at.run()
    assert "No results in" in at.error[0].value
