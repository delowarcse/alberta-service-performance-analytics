"""Release impact: did a change to the service move a KPI, and by how much?

Three methods, from weakest to strongest, each with a 95% confidence interval:

- before and after: the KPI over the weeks before the release against the
  weeks after it. Easy to explain, but anything else that changed at the same
  time (a trend, the season) is mixed into the answer;
- interrupted time series (segmented regression): a line fitted to the KPI
  week by week before the release is compared with the level after it, so
  the existing trend is allowed for. Weeks are counted from the release and
  weighted by their volume;
- A/B test: when part of the traffic saw the change first, chosen at random,
  the two groups are compared directly. Randomisation removes the confounding
  the other two methods can only reduce. A power calculation says how small
  an effect the test could have detected, and a sample ratio check confirms
  the split worked as intended.

The KPI must be a ratio (successes over trials, such as completed forms over
started forms). For synthetic data, where the true effect is known, a
simulation re-runs each method on many fresh draws from the same generator
and reports how often its interval contains the truth.
"""

from __future__ import annotations

import json
import math
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

from serviceperf import metrics
from serviceperf.config import ConfigError, ImpactConfig, KPIDictionary, ProjectConfig

# --------------------------------------------------------------------------
# Methods on a daily table with columns date, num, den
# --------------------------------------------------------------------------


def _ratio_var(num: np.ndarray, den: np.ndarray) -> tuple[float, float]:
    """A pooled ratio and its variance, treating blocks of days as the units.

    The variance comes from the spread across blocks (the linearisation
    estimator for a ratio), not from a binomial formula, because day-to-day
    variation in a rate is usually larger than coin-flip noise.
    """
    p = num.sum() / den.sum()
    n = len(num)
    if n < 2:
        return float(p), float("nan")
    resid = num - p * den
    var = n / (n - 1) * np.sum(resid**2) / den.sum() ** 2
    return float(p), float(var)


def _interval(est: float, se: float, alpha: float, df: float | None = None) -> tuple[float, float]:
    q = stats.t.ppf(1 - alpha / 2, df) if df else stats.norm.ppf(1 - alpha / 2)
    return float(est - q * se), float(est + q * se)


def _blocks(part: pd.DataFrame) -> pd.DataFrame:
    # Seven-day blocks: one day's noise carries into the next, so days are not
    # independent, but weeks nearly are. Day-level variances gave about 88%
    # coverage for a nominal 95% when this was developed; weekly blocks give
    # 91.5% in the demo's simulation, the rest being the bias this method
    # cannot remove.
    part = part.reset_index(drop=True)
    return part.groupby(part.index // 7)[["num", "den"]].sum()


def before_after(
    daily: pd.DataFrame, release, days: int, exclude=(None, None), alpha: float = 0.05
) -> dict:
    """The rate in the `days` usable days before the release against the days after."""
    release = pd.Timestamp(release)
    d = _drop_window(daily, *exclude)
    before = d[d["date"] < release].tail(days)
    after = d[d["date"] >= release].head(days)
    if len(before) < 14 or len(after) < 14:
        raise ConfigError(
            "Before and after needs at least 14 days on each side of the release; found "
            f"{len(before)} before and {len(after)} after"
        )
    b, a = _blocks(before), _blocks(after)
    p0, v0 = _ratio_var(b["num"].to_numpy(float), b["den"].to_numpy(float))
    p1, v1 = _ratio_var(a["num"].to_numpy(float), a["den"].to_numpy(float))
    diff = p1 - p0
    lo, hi = _interval(diff, math.sqrt(v0 + v1), alpha, df=len(b) + len(a) - 2)
    return {
        "method": "before and after",
        "before": {"start": _d(before["date"].min()), "end": _d(before["date"].max()),
                   "days": len(before), "rate": p0, "trials": float(before["den"].sum())},
        "after": {"start": _d(after["date"].min()), "end": _d(after["date"].max()),
                  "days": len(after), "rate": p1, "trials": float(after["den"].sum())},
        "estimate": diff,
        "ci_low": lo,
        "ci_high": hi,
    }  # fmt: skip


def _drop_window(daily: pd.DataFrame, start, end) -> pd.DataFrame:
    if start is None or end is None:
        return daily
    keep = (daily["date"] < pd.Timestamp(start)) | (daily["date"] > pd.Timestamp(end))
    return daily[keep]


def _d(ts) -> str:
    return str(pd.Timestamp(ts).date())


def its(
    daily: pd.DataFrame,
    release,
    exclude=(None, None),
    window_days: int | None = 91,
    day_of_week: bool = True,
    alpha: float = 0.05,
    frequency: str = "week",
) -> dict:
    """Segmented regression: level and slope change at the release.

    rate = b0 + b1 * t + b2 * after + b3 * time_since_release (+ weekday)

    The level change b2 is the immediate effect and b3 any change in trend.
    By default the days are summed into seven-day bins counted from the
    release, so no bin straddles it, and the model is fitted to the 91 days
    (13 weeks) either side. Over the demo's 200 simulated releases this gave
    94.0% coverage for a nominal 95% and no measurable bias; daily data with
    Newey-West errors (frequency: day) gave 88.5%, because the errors are
    correlated from day to day and Newey-West corrects that too little in
    samples this small. Using every day available biased the estimate,
    because the service's seasonal peak then fell inside the comparison.
    """
    from statsmodels.regression.linear_model import WLS

    release = pd.Timestamp(release)
    d = _drop_window(daily, *exclude).copy()
    d = d[d["den"] > 0]
    if window_days:
        lo = release - pd.Timedelta(days=window_days)
        hi = release + pd.Timedelta(days=window_days)
        # The window counts usable days before the release, so an excluded
        # experiment does not eat into the pre-period.
        if exclude[0] is not None:
            lo = lo - (pd.Timestamp(exclude[1]) - pd.Timestamp(exclude[0]) + pd.Timedelta(days=1))
        d = d[(d["date"] >= lo) & (d["date"] < hi)]
    step = 1
    if frequency == "week":
        step = 7
        by = d.groupby(np.floor((d["date"] - release).dt.days / 7).astype(int))
        d = by[["num", "den"]].sum().assign(days=by.size()).rename_axis("bin").reset_index()
        d = d[d["days"] >= 4]  # a week cut short by the excluded window or the data's ends
        d["date"] = release + pd.to_timedelta(d["bin"] * 7, unit="D")
        day_of_week = False
    pre, post = d[d["date"] < release], d[d["date"] >= release]
    if len(pre) < 6 or len(post) < 6:
        hint = " For a shorter series, set frequency: day for this impact." if step == 7 else ""
        raise ConfigError(
            "The time series needs at least 6 periods on each side of the release; found "
            f"{len(pre)} before and {len(post)} after.{hint}"
        )
    t = ((d["date"] - d["date"].min()).dt.days / step).to_numpy(float)
    after = (d["date"] >= release).to_numpy(float)
    since = np.where(after == 1, ((d["date"] - release).dt.days / step).to_numpy(float), 0.0)
    X = pd.DataFrame({"const": 1.0, "t": t, "after": after, "since": since})
    if day_of_week:
        dow = pd.get_dummies(d["date"].dt.dayofweek, prefix="dow", drop_first=True, dtype=float)
        X = pd.concat([X.reset_index(drop=True), dow.reset_index(drop=True)], axis=1)
    y = (d["num"] / d["den"]).to_numpy(float)
    w = d["den"].to_numpy(float)
    lags = None
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model = WLS(y, X, weights=w)
        if frequency == "day":
            # Newey-West lag: the usual rule of thumb, but at least a week.
            lags = max(7, int(4 * (len(y) / 100) ** (2 / 9)))
            fit = model.fit(cov_type="HAC", cov_kwds={"maxlags": lags})
        else:
            fit = model.fit()
    ci = fit.conf_int(alpha=alpha)
    X_cf = X.copy()
    X_cf["after"] = 0.0
    X_cf["since"] = 0.0
    per_30 = 30 / step
    series = pd.DataFrame(
        {
            "date": d["date"].to_numpy(),
            "rate": y,
            "trials": w,
            "fitted": np.asarray(fit.predict(X)),
            "counterfactual": np.where(after == 1, np.asarray(fit.predict(X_cf)), np.nan),
        }
    )
    return {
        "method": "interrupted time series",
        "estimate": float(fit.params["after"]),
        "ci_low": float(ci.loc["after", 0]),
        "ci_high": float(ci.loc["after", 1]),
        "p_value": float(fit.pvalues["after"]),
        "slope_change_per_30_days": float(fit.params["since"] * per_30),
        "slope_change_ci": [float(ci.loc["since", 0] * per_30), float(ci.loc["since", 1] * per_30)],
        "pre_slope_per_30_days": float(fit.params["t"] * per_30),
        "periods_before": len(pre),
        "periods_after": len(post),
        "first": _d(d["date"].min()),
        "last": _d(d["date"].max()),
        "frequency": frequency,
        "window_days": window_days,
        "newey_west_lags": lags,
        "r_squared": float(fit.rsquared),
        "series": series,
    }


def proportion_mde(p: float, n1: float, n2: float, alpha: float, power: float) -> float:
    """Smallest difference in proportions detectable with this power (two-sided)."""
    from statsmodels.stats.power import NormalIndPower

    h = NormalIndPower().solve_power(
        effect_size=None, nobs1=n1, alpha=alpha, power=power, ratio=n2 / n1
    )
    return float(math.sin(math.asin(math.sqrt(p)) + h / 2) ** 2 - p)


def required_trials(p: float, mde: float, alpha: float, power: float) -> int:
    """Trials needed in each arm to detect `mde` with this power (two-sided)."""
    from statsmodels.stats.power import NormalIndPower
    from statsmodels.stats.proportion import proportion_effectsize

    h = abs(proportion_effectsize(p + mde, p))
    n = NormalIndPower().solve_power(effect_size=h, alpha=alpha, power=power, ratio=1.0)
    return int(math.ceil(n))


def _two_proportions(x_c, n_c, x_t, n_t, alpha: float) -> dict:
    p_c, p_t = x_c / n_c, x_t / n_t
    diff = p_t - p_c
    # Unpooled standard error for the interval, pooled for the test of no
    # difference: the usual pairing, and the one statsmodels uses.
    se = math.sqrt(p_c * (1 - p_c) / n_c + p_t * (1 - p_t) / n_t)
    lo, hi = _interval(diff, se, alpha)
    pooled = (x_c + x_t) / (n_c + n_t)
    se0 = math.sqrt(pooled * (1 - pooled) * (1 / n_c + 1 / n_t))
    z = diff / se0 if se0 else float("nan")
    out = {"p_c": p_c, "p_t": p_t, "estimate": diff, "ci_low": lo, "ci_high": hi, "z": z}
    return {k: float(v) for k, v in out.items()}


def ab_test(
    x_c: float, n_c: float, x_t: float, n_t: float, alpha=0.05, power=0.8, share_t=0.5,
    mde: float | None = None,
) -> dict:  # fmt: skip
    """Two-proportion comparison of a treatment arm with a control arm."""
    if min(n_c, n_t) <= 0:
        raise ConfigError("The A/B test needs trials in both arms")
    if x_c > n_c or x_t > n_t:
        raise ConfigError(
            "The A/B test treats the KPI as a share of independent trials, but a numerator "
            "exceeds its denominator"
        )
    r = _two_proportions(x_c, n_c, x_t, n_t, alpha)
    p_c = r["p_c"]
    # Sample ratio mismatch: a split far from the plan means the randomisation
    # or the logging is broken, and the comparison cannot be trusted.
    srm = stats.chisquare([n_c, n_t], [(n_c + n_t) * (1 - share_t), (n_c + n_t) * share_t])
    out = {
        "method": "A/B test",
        "control": {"trials": float(n_c), "successes": float(x_c), "rate": p_c},
        "treatment": {"trials": float(n_t), "successes": float(x_t), "rate": r["p_t"]},
        "estimate": r["estimate"],
        "ci_low": r["ci_low"],
        "ci_high": r["ci_high"],
        "relative_lift": r["estimate"] / p_c if p_c else None,
        "z": r["z"],
        "p_value": float(2 * stats.norm.sf(abs(r["z"]))),
        "minimum_detectable_effect": proportion_mde(p_c, n_c, n_t, alpha, power),
        "power": power,
        "alpha": alpha,
        "planned_treatment_share": share_t,
        "sample_ratio_p_value": float(srm.pvalue),
        "sample_ratio_ok": bool(srm.pvalue >= 0.001),
    }
    if mde is not None:
        out["trials_needed_per_arm"] = required_trials(p_c, mde, alpha, power)
        out["planned_mde"] = mde
    return out


# --------------------------------------------------------------------------
# Checking the methods against a known truth
# --------------------------------------------------------------------------


def simulate_coverage(synth_cfg, imp: ImpactConfig, n_sims: int = 200, seed: int = 1000) -> dict:
    """Re-run every method on fresh synthetic draws and score it against the truth.

    Each draw comes from the generator settings that made the data, with a new
    seed, and is analysed with the settings in `imp`. A method whose 95%
    intervals contain the truth in about 95% of draws is calibrated.
    """
    from serviceperf import synth

    truth = synth_cfg.completion_effect
    rows = []
    exclude = (imp.exclude_start, imp.exclude_end)
    for i in range(n_sims):
        d = synth.simulate_daily(synth_cfg, seed=seed + i)
        d["date"] = pd.to_datetime(d["date"])
        daily = pd.DataFrame(
            {
                "date": d["date"],
                "num": d["completions_a"] + d["completions_b"],
                "den": d["starts_a"] + d["starts_b"],
            }
        )
        res = {
            "before and after": before_after(
                daily, imp.release_date, imp.before_after_days, exclude, imp.alpha
            ),
            "interrupted time series": its(
                daily,
                imp.release_date,
                exclude,
                imp.its_window_days,
                imp.day_of_week_effects,
                imp.alpha,
                imp.frequency,
            ),  # fmt: skip
        }
        if imp.experiment:
            e = d[(d["phase"] == "experiment")]
            res["A/B test"] = _two_proportions(
                e["completions_a"].sum(), e["starts_a"].sum(),
                e["completions_b"].sum(), e["starts_b"].sum(), imp.alpha,
            )  # fmt: skip
        for method, r in res.items():
            rows.append(
                {"method": method, "estimate": r["estimate"], "low": r["ci_low"],
                 "high": r["ci_high"]}
            )  # fmt: skip
    df = pd.DataFrame(rows)
    out = {
        "simulations": n_sims,
        "first_seed": seed,
        "true_effect": truth,
        "nominal_coverage": 1 - imp.alpha,
    }
    out["methods"] = {}
    for method, g in df.groupby("method", sort=False):
        err = g["estimate"] - truth
        out["methods"][method] = {
            "coverage": float(((g["low"] <= truth) & (truth <= g["high"])).mean()),
            "mean_estimate": float(g["estimate"].mean()),
            "bias": float(err.mean()),
            "rmse": float(np.sqrt((err**2).mean())),
            "mean_ci_width": float((g["high"] - g["low"]).mean()),
        }
    return out


# --------------------------------------------------------------------------
# Running an impact analysis from the config
# --------------------------------------------------------------------------


def _daily(con, cfg: ProjectConfig, kpi, dimension: str | None = None) -> pd.DataFrame:
    s = metrics.compute_series(con, cfg, kpi, "day", dimension=dimension)
    s = s[s["complete"]]
    out = s.rename(columns={"period_start": "date", "numerator": "num", "denominator": "den"})
    return out[["date", "num", "den"] + (["member"] if dimension else [])].reset_index(drop=True)


def run(con, cfg: ProjectConfig, kpis: KPIDictionary, imp: ImpactConfig) -> dict:
    kpi = kpis.get(imp.kpi)
    daily = _daily(con, cfg, kpi)
    exclude = (imp.exclude_start, imp.exclude_end)
    result = {
        "name": imp.name,
        "description": imp.description,
        "kpi": kpi.id,
        "kpi_name": kpi.name,
        "unit": kpi.unit,
        "release_date": str(imp.release_date),
        "excluded": [str(x) if x else None for x in exclude],
        "alpha": imp.alpha,
        "methods": {},
    }
    result["methods"]["before and after"] = before_after(
        daily, imp.release_date, imp.before_after_days, exclude, imp.alpha
    )
    result["methods"]["interrupted time series"] = its(
        daily, imp.release_date, exclude, imp.its_window_days, imp.day_of_week_effects,
        imp.alpha, imp.frequency,
    )  # fmt: skip
    if imp.experiment:
        e = imp.experiment
        arms = _daily(con, cfg, kpi, dimension=e.arm_column)
        arms = arms[(arms["date"] >= pd.Timestamp(e.start)) & (arms["date"] <= pd.Timestamp(e.end))]
        by = arms.groupby("member")[["num", "den"]].sum()
        missing = [a for a in (e.control, e.treatment) if a not in by.index]
        if missing:
            raise ConfigError(
                f"Impact '{imp.name}': no data for arm(s) {missing} in '{e.arm_column}' "
                f"between {e.start} and {e.end} (found {sorted(by.index)})"
            )
        result["methods"]["A/B test"] = ab_test(
            by.loc[e.control, "num"], by.loc[e.control, "den"],
            by.loc[e.treatment, "num"], by.loc[e.treatment, "den"],
            imp.alpha, imp.power, e.treatment_share, imp.minimum_detectable_effect,
        )  # fmt: skip
        result["experiment"] = {"start": str(e.start), "end": str(e.end),
                                "control": e.control, "treatment": e.treatment}  # fmt: skip
    if imp.true_effect is not None:
        result["true_effect"] = imp.true_effect
        for r in result["methods"].values():
            r["contains_truth"] = bool(r["ci_low"] <= imp.true_effect <= r["ci_high"])
    if imp.simulation:
        from serviceperf import synth

        path = imp.simulation.truth_file
        if not path.exists():
            raise ConfigError(f"Impact '{imp.name}': truth file not found: {path} (run perf synth)")
        truth = json.loads(path.read_text(encoding="utf-8"))
        synth_cfg = synth.SynthConfig(**truth["config"])
        result["simulation"] = simulate_coverage(
            synth_cfg, imp, imp.simulation.runs, imp.simulation.seed
        )
    result["narrative"] = narrative(result, kpi)
    return result


def _pts(kpi, v: float) -> str:
    if kpi.unit == "percent":
        return f"{v * 100:.1f} points"
    return metrics.fmt_value(kpi, v)


def _signed(kpi, v: float) -> str:
    return ("-" if v < 0 else "") + metrics.fmt_value(kpi, abs(v))


def _ci(kpi, r: dict, alpha: float) -> str:
    lo, hi = r["ci_low"], r["ci_high"]
    level = f"{1 - alpha:.0%} CI"
    if kpi.unit == "percent":
        return f"{level} {lo * 100:.1f} to {hi * 100:.1f}"
    return f"{level} {_signed(kpi, lo)} to {_signed(kpi, hi)}"


def _jump(kpi, v: float) -> str:
    return f"a {'rise' if v > 0 else 'fall'} of {_pts(kpi, abs(v))}"


def _span(a: str, b: str) -> str:
    """'September 2 to 30, 2025', or with months and years as needed."""
    x, y = pd.Timestamp(a), pd.Timestamp(b)
    if (x.year, x.month) == (y.year, y.month):
        return f"{x:%B} {x.day} to {y.day}, {y.year}"
    if x.year == y.year:
        return f"{x:%B} {x.day} to {y:%B} {y.day}, {y.year}"
    return f"{x:%B} {x.day}, {x.year} to {y:%B} {y.day}, {y.year}"


def narrative(result: dict, kpi) -> str:
    m = result["methods"]
    alpha = result.get("alpha", 0.05)
    parts = []
    if "A/B test" in m:
        ab = m["A/B test"]
        e = result["experiment"]
        diff = ab["estimate"]
        parts.append(
            f"In the A/B test from {_span(e['start'], e['end'])}, the "
            f"{kpi.name[0].lower() + kpi.name[1:]} was "
            f"{metrics.fmt_value(kpi, ab['treatment']['rate'])} on the new version and "
            f"{metrics.fmt_value(kpi, ab['control']['rate'])} on the old: "
            f"{_pts(kpi, abs(diff))} {'higher' if diff > 0 else 'lower'} "
            f"({_ci(kpi, ab, alpha)}, p {_p(ab['p_value'])}). With "
            f"{ab['control']['trials'] + ab['treatment']['trials']:,.0f} trials it had "
            f"{ab['power']:.0%} power to detect a difference of "
            f"{_pts(kpi, ab['minimum_detectable_effect'])}."
        )
        if not ab["sample_ratio_ok"]:
            parts.append(
                "Warning: the arms are not split as planned (sample ratio mismatch), so the "
                "comparison may be biased."
            )
    its_r = m["interrupted time series"]
    parts.append(
        f"The interrupted time series, which allows for the trend before the release, "
        f"estimates {_jump(kpi, its_r['estimate'])} at the release ({_ci(kpi, its_r, alpha)})."
    )
    ba = m["before and after"]
    parts.append(
        f"Comparing the {ba['before']['days']} days before with the {ba['after']['days']} days "
        f"after gives {_jump(kpi, ba['estimate'])} ({_ci(kpi, ba, alpha)}), but that comparison "
        "cannot separate the release from anything else that changed meanwhile."
    )
    if "true_effect" in result:
        inside = [method for method, r in m.items() if r["contains_truth"]]
        verdict = (
            "All three intervals contain it."
            if len(inside) == len(m)
            else f"It lies inside the interval of: {', '.join(inside) or 'none of them'}."
        )
        parts.append(
            f"Because the data are synthetic, the true effect is known: "
            f"{_pts(kpi, result['true_effect'])}. {verdict}"
        )
    return " ".join(parts)


def _p(p: float) -> str:
    return "< 0.001" if p < 0.001 else f"= {p:.3f}"


def write_results(results: list[dict], out_dir: Path) -> list[Path]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    clean = []
    for i, r in enumerate(results):
        r = json.loads(json.dumps(r, default=_jsonable))
        series = results[i]["methods"]["interrupted time series"]["series"]
        path = out_dir / f"impact_{i + 1}_series.csv"
        series.to_csv(path, index=False)
        paths.append(path)
        r["methods"]["interrupted time series"]["series"] = path.name
        clean.append(r)
    path = out_dir / "impact.json"
    path.write_text(json.dumps(clean, indent=2), encoding="utf-8")
    return [path, *paths]


def _jsonable(o):
    if isinstance(o, pd.DataFrame):
        return None
    if isinstance(o, np.integer | np.floating):
        return o.item()
    return str(o)
