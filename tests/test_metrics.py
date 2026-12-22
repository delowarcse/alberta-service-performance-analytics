import json

import duckdb
import numpy as np
import pandas as pd
import pytest

from serviceperf import metrics, warehouse
from serviceperf.config import KPI, ConfigError, load_config

FREQS = ["day", "week", "month", "quarter", "year", "fiscal_quarter", "fiscal_year"]


def _kpi(**kw) -> KPI:
    base = dict(
        id="k", name="Thing", group="g", fact="f", expression="count(*)", unit="count",
        definition="d", formula="f", plain_language="p", data_source="s", owner="o",
    )  # fmt: skip
    base.update(kw)
    return KPI.model_validate(base)


@pytest.mark.parametrize("start_month", [4, 1, 10])
@pytest.mark.parametrize("freq", FREQS)
def test_sql_and_python_periods_agree(freq, start_month):
    con = duckdb.connect()
    days = pd.date_range("2023-12-25", "2025-04-10", freq="5D")
    got = con.execute(
        f"SELECT {metrics.period_sql(freq, start_month)} FROM (SELECT unnest(?) AS date)",
        [list(days.date)],
    ).fetchall()
    for day, (sql_start,) in zip(days, got, strict=True):
        py = metrics.period_start(day, freq, start_month)
        assert pd.Timestamp(sql_start) == py, (freq, start_month, day)
        assert py <= day <= metrics.period_end(py, freq)


def test_labels_and_ends():
    ts = pd.Timestamp("2026-01-05")
    assert metrics.period_label(ts, "day") == "January 5, 2026"
    assert metrics.period_label(ts, "week") == "week of January 5, 2026"
    assert metrics.period_label(ts, "month") == "January 2026"
    assert metrics.period_label(ts, "quarter") == "Q1 2026"
    assert metrics.period_label(pd.Timestamp("2026-01-01"), "fiscal_quarter") == "Q4 2025-26"
    assert metrics.period_label(pd.Timestamp("2025-04-01"), "fiscal_year") == "2025-26"
    assert metrics.period_label(pd.Timestamp("2025-01-01"), "fiscal_year", 1) == "2025"
    assert metrics.period_end(pd.Timestamp("2024-02-01"), "month") == pd.Timestamp("2024-02-29")
    assert metrics.period_end(pd.Timestamp("2025-04-01"), "fiscal_year") == pd.Timestamp(
        "2026-03-31"
    )
    assert metrics.year_ago(pd.Timestamp("2026-06-30"), "day").day_name() == "Tuesday"


@pytest.mark.parametrize(
    ("direction", "value", "expected"),
    [
        ("higher_is_better", 0.81, "met"),
        ("higher_is_better", 0.79, "near"),
        ("higher_is_better", 0.70, "not met"),
        ("lower_is_better", 0.79, "met"),
        ("lower_is_better", 0.81, "near"),
        ("lower_is_better", 0.90, "not met"),
        ("neutral", 0.815, "met"),
        ("neutral", 0.90, "not met"),
    ],
)
def test_target_status(direction, value, expected):
    k = _kpi(unit="percent", direction=direction, target=0.8, target_tolerance=0.02)
    assert metrics.target_status(k, value) == expected
    assert metrics.target_status(_kpi(), 5.0) == "no target"
    assert metrics.target_status(k, float("nan")) == "no target"


def test_formatting():
    pct = _kpi(unit="percent", direction="higher_is_better")
    assert metrics.fmt_value(pct, 0.6904) == "69.0%"
    assert metrics.compare(pct, 0.70, 0.694, "May") == "0.6 points higher than May (better)"
    assert metrics.compare(pct, 0.70, 0.7, "May") == "the same as May"
    cost = _kpi(unit="currency", direction="lower_is_better")
    assert metrics.compare(cost, 6.88, 6.72, "May") == "$0.16 (2.4%) higher than May (worse)"
    assert metrics.fmt_value(_kpi(unit="days", decimals=2), 3.14159) == "3.14 days"
    assert metrics.compare(_kpi(), 5, 0, "x") == "5 higher than x"
    assert metrics.compare(_kpi(), None, 1, "x") is None
    assert metrics.fmt_value(_kpi(), float("nan")) == "n/a"


def _series(values, freq="month", start="2020-01-01", den=None):
    starts = pd.date_range(start, periods=len(values), freq={"month": "MS", "day": "D"}[freq])
    return pd.DataFrame(
        {
            "period_start": starts,
            "period_label": [metrics.period_label(s, freq) for s in starts],
            "value": values,
            "numerator": np.nan,
            "denominator": np.nan if den is None else den,
            "reportable": True,
        }
    )


def test_analyse_finds_trend_season_and_anomaly():
    rng = np.random.default_rng(1)
    n = 60
    t = np.arange(n)
    # Peaks in July (t = 6, 18, ...), rises 5 a month, and drops once in May 2023.
    y = 1000 + 5 * t + 100 * np.cos(2 * np.pi * (t - 6) / 12) + rng.normal(0, 10, n)
    y[40] -= 150
    a = metrics.analyse(_series(y), "month")
    assert a["seasonality"]["label"] == "strong" and a["seasonality"]["peak"] == "July"
    assert a["trend"]["direction"] == "rising"
    assert a["trend"]["slope_per_year"] == pytest.approx(60, rel=0.15)
    flagged = {x["period_start"] for x in a["anomalies"]}
    worst = min(a["anomalies"], key=lambda x: x["z"])
    assert worst["period_start"] == "2023-05-01" and worst["direction"] == "low"
    # The drop must not distort May's seasonal estimate into "echoes" in other years.
    assert not flagged & {"2020-05-01", "2021-05-01", "2022-05-01", "2024-05-01"}


def test_analyse_short_flat_and_gappy_series():
    assert metrics.analyse(_series([1.0, 2, 3]), "month")["trend"]["reason"].startswith("needs")
    rng = np.random.default_rng(2)
    flat = metrics.analyse(_series(100 + rng.normal(0, 1, 10)), "month")
    assert flat["trend"]["direction"] == "flat"
    assert not flat["seasonality"]["estimated"]  # 10 months is too short for STL
    assert flat["anomaly_method"] == "none" and flat["anomalies"] == []
    gappy = _series(np.arange(20.0))
    gappy.loc[2:6, "reportable"] = False
    assert metrics.analyse(gappy, "month")["trend"]["reason"] == "too many periods without a value"


def test_noise_has_no_season_and_few_flags():
    rng = np.random.default_rng(3)
    a = metrics.analyse(_series(0.6 + rng.normal(0, 0.02, 400), "day"), "day")
    assert a["seasonality"]["label"] == "not significant"
    assert len(a["anomalies"]) <= 1


@pytest.fixture
def con_cfg(project):
    cfg, kpis = load_config(project)
    db = cfg.output_dir / "w.duckdb"
    warehouse.ingest(cfg, db, log=lambda m: None)
    con = duckdb.connect(str(db), read_only=True)
    yield con, cfg, kpis
    con.close()


def test_count_series_and_completeness(con_cfg, synth_dir):
    con, cfg, kpis = con_cfg
    s = metrics.compute_series(con, cfg, kpis.get("sessions"), "month")
    raw = pd.read_csv(synth_dir / "sessions.csv", parse_dates=["session_date"])
    assert s["value"].sum() == len(raw)
    assert list(s["period_label"]) == ["August 2025", "September 2025", "October 2025"]
    assert s["complete"].all() and s["reportable"].all()
    weeks = metrics.compute_series(con, cfg, kpis.get("sessions"), "week")
    # August 1, 2025 is a Friday: the first week starts before the data does.
    assert not weeks["complete"].iloc[0] and weeks["complete"].iloc[1]


def test_ratio_series_dimension_and_cross_fact(con_cfg, synth_dir):
    con, cfg, kpis = con_cfg
    raw = pd.read_csv(synth_dir / "sessions.csv", parse_dates=["session_date"])
    s = metrics.compute_series(con, cfg, kpis.get("completion_rate"), "month")
    aug = raw[raw["session_date"].dt.month == 8]
    expected = aug["form_completed"].sum() / aug["form_started"].sum()
    assert s["value"].iloc[0] == pytest.approx(expected)
    d = metrics.compute_series(con, cfg, kpis.get("completion_rate"), "month", "device")
    assert set(d["member"]) == {"desktop", "mobile", "tablet"}
    assert d.groupby("period_start")["denominator"].sum().iloc[0] == aug["form_started"].sum()
    c = metrics.compute_series(con, cfg, kpis.get("cost_per_completion"), "month")
    costs = pd.read_csv(synth_dir / "costs.csv")
    assert c["value"].iloc[0] == pytest.approx(
        costs["operating_cost"].iloc[0] / aug["form_completed"].sum()
    )


def test_maturity_and_errors(con_cfg):
    con, cfg, kpis = con_cfg
    k = kpis.get("completion_rate").model_copy(update={"maturity_days": 20})
    s = metrics.compute_series(con, cfg, k, "month")
    assert list(s["mature"]) == [True, True, False]
    r = metrics.compute_kpi(con, cfg, k, with_dimensions=False)
    assert r.latest["period_label"] == "September 2025"
    assert r.latest["provisional_periods"] == ["October 2025"]
    assert r.latest["previous"]["period_label"] == "August 2025"
    assert r.latest["year_ago"] is None
    with pytest.raises(ConfigError, match="cannot be shown by day"):
        metrics.compute_series(con, cfg, kpis.get("cost_per_completion"), "day")
    with pytest.raises(ConfigError, match="has no dimension 'browser'"):
        metrics.compute_series(con, cfg, kpis.get("sessions"), "month", "browser")
    bad = kpis.get("sessions").model_copy(update={"expression": "sum(nope)"})
    with pytest.raises(ConfigError, match="SQL for fact 'sessions' failed"):
        metrics.compute_series(con, cfg, bad, "month")


def test_compute_all_and_write(con_cfg, tmp_path):
    con, cfg, kpis = con_cfg
    results = metrics.compute_all(con, cfg, kpis, log=lambda m: None)
    assert [r.kpi.id for r in results] == ["sessions", "completion_rate", "cost_per_completion"]
    text = results[1].narrative
    assert text.startswith("Completion rate: ") and "in October 2025" in text
    assert "than September 2025" in text
    paths = metrics.write_results(results, tmp_path)
    assert {p.name for p in paths} >= {"kpi_values.parquet", "kpi_dimensions.csv"}
    summary = json.loads((tmp_path / "kpi_summary.json").read_text())
    assert summary[1]["latest"]["status"] in {"met", "near", "not met"}
    values = pd.read_parquet(tmp_path / "kpi_values.parquet")
    assert set(values["kpi_id"]) == {"sessions", "completion_rate", "cost_per_completion"}
    dims = pd.read_parquet(tmp_path / "kpi_dimensions.parquet")
    assert set(dims["dimension"]) == {"device"}


def test_narrative_without_data():
    assert "no complete period" in metrics.narrative(_kpi(), None, {}, "month")


def test_yearly_series_compare_with_neighbours():
    years = pd.date_range("2010-01-01", periods=12, freq="YS")
    y = np.linspace(100, 210, 12)
    y[6] = 400  # one year far out of line
    df = pd.DataFrame(
        {
            "period_start": years,
            "period_label": [str(x.year) for x in years],
            "value": y,
            "numerator": np.nan,
            "denominator": np.nan,
            "reportable": True,
        }
    )
    a = metrics.analyse(df, "year")
    assert a["anomaly_method"] == "neighbours"
    assert [x["period_label"] for x in a["anomalies"]] == ["2016"]


def test_season_positions_name_their_months():
    assert metrics.season_position(pd.Timestamp("2026-01-01"), "fiscal_quarter", 4) == (
        "Q4 (January to March)"
    )
    assert metrics.season_position(pd.Timestamp("2026-04-01"), "quarter", 4) == (
        "Q2 (April to June)"
    )
    assert metrics.season_position(pd.Timestamp("2026-04-06"), "day", 4) == "Monday"
