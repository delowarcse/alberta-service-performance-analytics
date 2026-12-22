import json
import math

import numpy as np
import pandas as pd
import pytest
import yaml
from statsmodels.stats.proportion import proportions_ztest

from serviceperf import impact, synth, warehouse
from serviceperf.config import KPI, ConfigError, ImpactConfig, load_config

RELEASE = "2025-10-01"
EXCLUDE = ("2025-09-02", "2025-09-30")


def _daily(seed: int = 7) -> pd.DataFrame:
    d = synth.simulate_daily(synth.SynthConfig(), seed=seed)
    return pd.DataFrame(
        {
            "date": pd.to_datetime(d["date"]),
            "num": d["completions_a"] + d["completions_b"],
            "den": d["starts_a"] + d["starts_b"],
        }
    )


def _step_series(jump: float = 0.05, slope_per_day: float = 0.0001) -> pd.DataFrame:
    dates = pd.date_range("2025-01-01", "2025-12-31")
    rate = 0.5 + slope_per_day * np.arange(len(dates)) + jump * (dates >= RELEASE)
    den = np.full(len(dates), 1000.0)
    return pd.DataFrame({"date": dates, "num": rate * den, "den": den})


def test_ab_test_matches_textbook_formulas():
    r = impact.ab_test(600, 1000, 660, 1000)
    assert r["estimate"] == pytest.approx(0.06)
    se = math.sqrt(0.6 * 0.4 / 1000 + 0.66 * 0.34 / 1000)
    assert r["ci_low"] == pytest.approx(0.06 - 1.959964 * se, abs=1e-6)
    assert r["ci_high"] == pytest.approx(0.06 + 1.959964 * se, abs=1e-6)
    z, p = proportions_ztest([660, 600], [1000, 1000])
    assert r["z"] == pytest.approx(z)
    assert r["p_value"] == pytest.approx(p)
    assert r["relative_lift"] == pytest.approx(0.1)
    assert r["sample_ratio_ok"]
    assert "trials_needed_per_arm" not in r


def test_sample_ratio_mismatch_follows_the_planned_split():
    assert not impact.ab_test(600, 1000, 780, 1300)["sample_ratio_ok"]
    # The same 30/70 split is fine when it was the plan.
    r = impact.ab_test(300, 500, 700, 1170, share_t=0.7)
    assert r["sample_ratio_ok"]
    assert r["planned_treatment_share"] == 0.7


def test_ab_test_rejects_impossible_counts():
    with pytest.raises(ConfigError, match="exceeds its denominator"):
        impact.ab_test(11, 10, 5, 10)
    with pytest.raises(ConfigError, match="both arms"):
        impact.ab_test(0, 0, 5, 10)


def test_power_calculations_agree_with_each_other_and_the_rule_of_thumb():
    n = 4000
    mde = impact.proportion_mde(0.6, n, n, 0.05, 0.8)
    assert 0.02 < mde < 0.04
    assert abs(impact.required_trials(0.6, mde, 0.05, 0.8) - n) <= 1
    # Lehr's rule: 16 p (1 - p) / d^2 per arm for 80% power at the 5% level.
    assert impact.required_trials(0.5, 0.05, 0.05, 0.8) == pytest.approx(1600, rel=0.05)
    r = impact.ab_test(600, 1000, 660, 1000, mde=0.05)
    assert r["trials_needed_per_arm"] == impact.required_trials(0.6, 0.05, 0.05, 0.8)


def test_ratio_variance_reduces_to_the_standard_error_of_the_mean():
    rates = np.array([0.5, 0.6, 0.55, 0.65])
    p, v = impact._ratio_var(rates * 100, np.full(4, 100.0))
    assert p == pytest.approx(rates.mean())
    assert v == pytest.approx(rates.var(ddof=1) / 4)
    assert math.isnan(impact._ratio_var(np.array([5.0]), np.array([10.0]))[1])


@pytest.mark.parametrize("frequency", ["week", "day"])
def test_its_recovers_an_exact_step_and_trend(frequency):
    r = impact.its(_step_series(), RELEASE, frequency=frequency)
    assert r["estimate"] == pytest.approx(0.05, abs=1e-9)
    assert r["slope_change_per_30_days"] == pytest.approx(0, abs=1e-9)
    assert r["pre_slope_per_30_days"] == pytest.approx(0.003, abs=1e-9)
    s = r["series"]
    post = s[s["date"] >= RELEASE]
    assert np.allclose(post["fitted"] - post["counterfactual"], 0.05)
    assert s.loc[s["date"] < RELEASE, "counterfactual"].isna().all()


def test_its_weeks_start_at_the_release_and_the_window_skips_the_exclusion():
    r = impact.its(_daily(), RELEASE, EXCLUDE, window_days=91)
    # 13 usable weeks each side, so the excluded month does not shorten the
    # pre-period. The week that holds September 2 keeps its other 6 days.
    assert (r["periods_before"], r["periods_after"]) == (13, 13)
    assert (r["first"], r["last"]) == ("2025-06-04", "2025-12-24")
    days = (r["series"]["date"] - pd.Timestamp(RELEASE)).dt.days
    assert (days % 7 == 0).all()
    assert r["frequency"] == "week" and r["newey_west_lags"] is None
    assert r["ci_low"] < 0.06 < r["ci_high"]


def test_its_needs_six_periods_each_side():
    daily = _daily()
    with pytest.raises(ConfigError, match="found 13 before and 3 after. For a shorter series"):
        impact.its(daily[daily["date"] < "2025-10-20"], RELEASE)


def test_daily_its_uses_newey_west():
    r = impact.its(_daily(), RELEASE, EXCLUDE, window_days=91, frequency="day")
    assert r["newey_west_lags"] >= 7
    assert r["periods_after"] == 91


def test_before_after_pools_the_usable_days_either_side():
    daily = _daily()
    r = impact.before_after(daily, RELEASE, 56, EXCLUDE)
    assert (r["before"]["start"], r["before"]["end"]) == ("2025-07-08", "2025-09-01")
    assert (r["after"]["start"], r["after"]["end"]) == ("2025-10-01", "2025-11-25")
    b = daily[(daily["date"] >= "2025-07-08") & (daily["date"] <= "2025-09-01")]
    # A ratio of sums, so busy days count for more than quiet ones.
    assert r["before"]["rate"] == pytest.approx(b["num"].sum() / b["den"].sum())
    assert r["ci_low"] < r["estimate"] < r["ci_high"]
    with pytest.raises(ConfigError, match="14 days"):
        impact.before_after(daily[daily["date"] < "2025-10-10"], RELEASE, 56)


def test_simulation_shows_the_methods_recover_the_true_effect():
    imp = ImpactConfig(
        name="x", kpi="k", release_date=RELEASE, exclude_start=EXCLUDE[0],
        exclude_end=EXCLUDE[1], true_effect=0.06,
        experiment={"arm_column": "arm", "control": "A", "treatment": "B",
                    "start": EXCLUDE[0], "end": EXCLUDE[1]},
    )  # fmt: skip
    sim = impact.simulate_coverage(synth.SynthConfig(), imp, n_sims=40, seed=500)
    assert sim["simulations"] == 40 and sim["true_effect"] == 0.06
    m = sim["methods"]
    for method in ("interrupted time series", "A/B test"):
        assert m[method]["coverage"] >= 0.85, method
        assert abs(m[method]["bias"]) < 0.005, method
    # Randomisation makes the A/B test the sharpest of the unbiased methods.
    assert m["A/B test"]["mean_ci_width"] < m["interrupted time series"]["mean_ci_width"]


def _kpi(unit: str = "percent") -> KPI:
    return KPI.model_validate(
        dict(
            id="k", name="Completion rate", group="g", fact="f",
            numerator={"expression": "sum(a)"}, denominator={"expression": "sum(b)"},
            unit=unit, definition="d", formula="f", plain_language="p",
            data_source="s", owner="o",
        )
    )  # fmt: skip


def _fake(estimate, low, high, inside, **extra) -> dict:
    return {"estimate": estimate, "ci_low": low, "ci_high": high, "contains_truth": inside, **extra}


def test_narrative_names_the_intervals_that_contain_the_truth():
    result = {
        "methods": {
            "before and after": _fake(
                0.004, -0.01, 0.018, True, before={"days": 28}, after={"days": 28}
            ),
            "interrupted time series": _fake(-0.02, -0.03, -0.01, False),
        },
        "true_effect": 0.0,
    }
    text = impact.narrative(result, _kpi())
    assert "estimates a fall of 2.0 points at the release (95% CI -3.0 to -1.0)" in text
    assert "Comparing the 28 days before with the 28 days after gives a rise of 0.4" in text
    assert text.endswith("It lies inside the interval of: before and after.")


def test_narrative_warns_about_a_sample_ratio_mismatch():
    ab = impact.ab_test(600, 1000, 780, 1300)
    result = {
        "methods": {
            "A/B test": ab,
            "interrupted time series": _fake(0.02, 0.01, 0.03, None),
            "before and after": _fake(0.02, 0.01, 0.03, None, before={"days": 56},
                                      after={"days": 56}),
        },
        "experiment": {"start": "2025-08-28", "end": "2025-09-03"},
    }  # fmt: skip
    text = impact.narrative(result, _kpi())
    assert text.startswith("In the A/B test from August 28 to September 3, 2025,")
    assert "sample ratio mismatch" in text
    assert "true effect" not in text


def test_narrative_in_other_units_and_levels():
    result = {
        "alpha": 0.1,
        "methods": {
            "interrupted time series": _fake(-0.5, -0.8, -0.2, None),
            "before and after": _fake(0.25, -0.1, 0.6, None, before={"days": 56},
                                      after={"days": 56}),
        },
    }  # fmt: skip
    kpi = _kpi("currency")
    text = impact.narrative(result, kpi)
    assert "a fall of $0.50 at the release (90% CI -$0.80 to -$0.20)" in text
    assert "a rise of $0.25 (90% CI -$0.10 to $0.60)" in text


@pytest.mark.parametrize(
    ("a", "b", "text"),
    [
        ("2025-09-02", "2025-09-30", "September 2 to 30, 2025"),
        ("2025-08-28", "2025-09-03", "August 28 to September 3, 2025"),
        ("2025-12-15", "2026-01-12", "December 15, 2025 to January 12, 2026"),
    ],
)
def test_span(a, b, text):
    assert impact._span(a, b) == text


@pytest.fixture
def con_cfg(project, synth_dir):
    raw = yaml.safe_load(project.read_text(encoding="utf-8"))
    # The fixture's data run from August to October 2025, too short for
    # 13 weekly bins either side, so this analysis is daily.
    raw["impact"] = [
        {
            "name": "Address lookup",
            "kpi": "completion_rate",
            "release_date": RELEASE,
            "exclude_start": EXCLUDE[0],
            "exclude_end": EXCLUDE[1],
            "frequency": "day",
            "before_after_days": 28,
            "experiment": {"arm_column": "arm", "control": "A", "treatment": "B",
                           "start": EXCLUDE[0], "end": EXCLUDE[1]},
            "minimum_detectable_effect": 0.05,
            "true_effect": 0.06,
            "simulation": {"truth_file": str(synth_dir / "truth.json"), "runs": 10},
        }
    ]  # fmt: skip
    project.write_text(yaml.safe_dump(raw), encoding="utf-8")
    cfg, kpis = load_config(project)
    db = cfg.output_dir / "w.duckdb"
    warehouse.ingest(cfg, db, log=lambda m: None)
    con = warehouse.connect(db, read_only=True)
    yield con, cfg, kpis
    con.close()


def test_run_and_write_results(con_cfg, tmp_path):
    con, cfg, kpis = con_cfg
    imp = cfg.impact[0]
    res = impact.run(con, cfg, kpis, imp)
    assert list(res["methods"]) == ["before and after", "interrupted time series", "A/B test"]
    ab = res["methods"]["A/B test"]
    # The arms hold every started form in the experiment window, and nothing else.
    sessions = pd.read_csv(cfg.sources[0].path)
    exp = sessions[sessions["experiment_arm"].notna()]
    assert ab["control"]["trials"] + ab["treatment"]["trials"] == exp["form_started"].sum()
    assert ab["trials_needed_per_arm"] > 0
    assert all("contains_truth" in r for r in res["methods"].values())
    assert res["simulation"]["simulations"] == 10
    assert "the true effect is known: 6.0 points" in res["narrative"]

    paths = impact.write_results([res], tmp_path / "out")
    saved = json.loads(paths[0].read_text(encoding="utf-8"))
    assert saved[0]["methods"]["interrupted time series"]["series"] == "impact_1_series.csv"
    series = pd.read_csv(paths[1])
    assert list(series.columns) == ["date", "rate", "trials", "fitted", "counterfactual"]
    its_r = res["methods"]["interrupted time series"]
    assert len(series) == its_r["periods_before"] + its_r["periods_after"]


def test_run_reports_a_missing_arm(con_cfg):
    con, cfg, kpis = con_cfg
    imp = cfg.impact[0].model_copy(deep=True)
    imp.experiment.treatment = "C"
    with pytest.raises(ConfigError, match=r"no data for arm\(s\) \['C'\]"):
        impact.run(con, cfg, kpis, imp)


def test_run_reports_a_missing_truth_file(con_cfg, tmp_path):
    con, cfg, kpis = con_cfg
    imp = cfg.impact[0].model_copy(deep=True)
    imp.simulation.truth_file = tmp_path / "nope.json"
    with pytest.raises(ConfigError, match="run perf synth"):
        impact.run(con, cfg, kpis, imp)
