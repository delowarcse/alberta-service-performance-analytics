"""The KPI engine: compute every KPI in the dictionary from the warehouse.

For each KPI and reporting period it computes the value (and, for ratios, the
numerator and denominator), whether the period is complete and mature, and
the status against target. Over the series of reportable periods it then
estimates:

- seasonality, with STL (seasonal-trend decomposition using LOESS, Cleveland
  et al. 1990) and the seasonal strength measure of Wang, Smith and Hyndman
  (2006);
- trend, as a Theil-Sen slope with a Mann-Kendall test, both on the
  seasonally adjusted values so that a seasonal peak is not read as a trend;
- anomalies, as robust z-scores (median and MAD) of the STL remainder beyond
  3.5 (Iglewicz and Hoaglin 1993), so one unusual period stands out without
  inflating the yardstick it is measured against. For ratios the remainder is
  first scaled by the square root of each period's denominator.

Each KPI also gets a plain-language summary written from those numbers.
"""

from __future__ import annotations

import json
import math
import warnings
from dataclasses import dataclass, field
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
from scipy import stats

from serviceperf.config import FREQUENCY_RANK, KPI, ConfigError, KPIDictionary, ProjectConfig
from serviceperf.warehouse import q

SEASON_LENGTH = {"day": 7, "week": 52, "month": 12, "quarter": 4, "fiscal_quarter": 4}
PERIODS_PER_YEAR = {
    "day": 365.25,
    "week": 52.18,
    "month": 12,
    "quarter": 4,
    "fiscal_quarter": 4,
    "year": 1,
    "fiscal_year": 1,
}
DEFAULT_DECIMALS = {
    "count": 0,
    "percent": 1,
    "ratio": 2,
    "days": 1,
    "hours": 1,
    "minutes": 1,
    "seconds": 0,
    "currency": 2,
    "score": 2,
}
UNIT_WORDS = {"days": "days", "hours": "hours", "minutes": "minutes", "seconds": "seconds"}
ANOMALY_Z = 3.5
TREND_ALPHA = 0.05
SEASON_ALPHA = 0.001
MIN_TREND_POINTS = 6


# --------------------------------------------------------------------------
# Periods
# --------------------------------------------------------------------------


def period_sql(freq: str, fiscal_start_month: int, col: str = "date") -> str:
    """SQL for the first day of the period that contains `col`."""
    c = q(col)
    if freq == "day":
        return f"CAST({c} AS DATE)"
    if freq in ("week", "month", "quarter", "year"):
        return f"CAST(date_trunc('{freq}', {c}) AS DATE)"
    unit = "quarter" if freq == "fiscal_quarter" else "year"
    shift = fiscal_start_month - 1
    # Shift into a calendar whose year starts in January, truncate, shift back.
    return (
        f"CAST(date_trunc('{unit}', {c} - INTERVAL {shift} MONTH) + INTERVAL {shift} MONTH AS DATE)"
    )


def _length(freq: str):
    return {
        "day": pd.Timedelta(days=1),
        "week": pd.Timedelta(days=7),
        "month": pd.DateOffset(months=1),
        "quarter": pd.DateOffset(months=3),
        "fiscal_quarter": pd.DateOffset(months=3),
        "year": pd.DateOffset(years=1),
        "fiscal_year": pd.DateOffset(years=1),
    }[freq]


def period_start(ts, freq: str, fiscal_start_month: int = 4) -> pd.Timestamp:
    ts = pd.Timestamp(ts).normalize()
    if freq == "day":
        return ts
    if freq == "week":
        return ts - pd.Timedelta(days=ts.weekday())
    if freq == "month":
        return ts.replace(day=1)
    if freq == "quarter":
        return ts.to_period("Q").start_time
    if freq == "year":
        return ts.replace(month=1, day=1)
    shift = pd.DateOffset(months=fiscal_start_month - 1)
    base = (ts - shift).to_period("Q" if freq == "fiscal_quarter" else "Y").start_time
    return base + shift


def period_end(start, freq: str) -> pd.Timestamp:
    return pd.Timestamp(start) + _length(freq) - pd.Timedelta(days=1)


def year_ago(start, freq: str) -> pd.Timestamp:
    start = pd.Timestamp(start)
    if freq == "day":
        return start - pd.Timedelta(days=364)  # same weekday
    if freq == "week":
        return start - pd.Timedelta(weeks=52)
    return start - pd.DateOffset(years=1)


def _fiscal(start: pd.Timestamp, s: int) -> tuple[int, int]:
    fy = start.year if start.month >= s else start.year - 1
    return fy, ((start.month - s) % 12) // 3 + 1


def period_label(start, freq: str, fiscal_start_month: int = 4) -> str:
    d = pd.Timestamp(start)
    s = fiscal_start_month
    if freq == "day":
        return f"{d:%B} {d.day}, {d.year}"
    if freq == "week":
        return f"week of {d:%B} {d.day}, {d.year}"
    if freq == "month":
        return f"{d:%B %Y}"
    if freq == "quarter":
        return f"Q{d.quarter} {d.year}"
    if freq == "year":
        return str(d.year)
    fy, fq = _fiscal(d, s)
    year = str(fy) if s == 1 else f"{fy}-{(fy + 1) % 100:02d}"
    return f"Q{fq} {year}" if freq == "fiscal_quarter" else year


def season_position(start: pd.Timestamp, freq: str, s: int) -> str:
    """Where a period sits in its yearly (or, for days, weekly) cycle."""
    d = pd.Timestamp(start)
    if freq == "day":
        return f"{d:%A}"
    if freq == "week":
        return f"week {d.isocalendar().week}"
    if freq == "month":
        return f"{d:%B}"
    first = d.replace(day=1)
    months = f"{first:%B} to {(first + pd.DateOffset(months=2)):%B}"
    if freq == "quarter":
        return f"Q{d.quarter} ({months})"
    return f"Q{_fiscal(d, s)[1]} ({months})"


# --------------------------------------------------------------------------
# Computing a KPI
# --------------------------------------------------------------------------


@dataclass
class Coverage:
    start: pd.Timestamp
    end: pd.Timestamp


def fact_coverage(con, cfg: ProjectConfig, fact_name: str) -> Coverage:
    f = cfg.fact(fact_name)
    a, b = con.execute(f"SELECT min(date), max(date) FROM v_{fact_name}").fetchall()[0]
    if a is None:
        raise ConfigError(f"Fact '{fact_name}' has no rows")
    # A row stands for its whole period: a quarterly total dated April 1 covers to June 30.
    last = period_end(period_start(b, f.period, cfg.fiscal_year_start_month), f.period)
    return Coverage(pd.Timestamp(a), last)


def kpi_coverage(con, cfg: ProjectConfig, kpi: KPI) -> Coverage:
    covs = [fact_coverage(con, cfg, f) for f in sorted(kpi.facts_used())]
    return Coverage(max(c.start for c in covs), min(c.end for c in covs))


def _check_frequency(cfg: ProjectConfig, kpi: KPI, freq: str) -> None:
    for fname in kpi.facts_used():
        period = cfg.fact(fname).period
        if FREQUENCY_RANK[freq] < FREQUENCY_RANK[period]:
            raise ConfigError(
                f"KPI '{kpi.id}' cannot be shown by {freq}: fact '{fname}' has one row per {period}"
            )


def _aggregate(con, cfg, kpi: KPI, fact: str, expression: str, wheres, freq, dimension):
    p = period_sql(freq, cfg.fiscal_year_start_month)
    dim = f", CAST({q(dimension)} AS VARCHAR) AS member" if dimension else ""
    where = " AND ".join(f"({w})" for w in wheres if w) or "TRUE"
    sql = (
        f"SELECT {p} AS period_start{dim}, CAST({expression} AS DOUBLE) AS v "
        f"FROM v_{fact} WHERE {where} GROUP BY ALL"
    )
    try:
        df = con.execute(sql).df()
    except duckdb.Error as exc:
        raise ConfigError(
            f"KPI '{kpi.id}': the SQL for fact '{fact}' failed: {exc}\n"
            f"KPI expressions may use the fact's measures, dimensions and date attributes."
        ) from exc
    df["period_start"] = pd.to_datetime(df["period_start"])
    return df


def compute_series(
    con, cfg: ProjectConfig, kpi: KPI, freq: str | None = None, dimension: str | None = None
) -> pd.DataFrame:
    """One row per period (and dimension member): value, numerator, denominator, flags."""
    freq = freq or kpi.frequency
    _check_frequency(cfg, kpi, freq)
    # Any dimension of the KPI's facts will do; kpi.dimensions only chooses
    # the drill-downs shown by default.
    if dimension:
        for fname in kpi.facts_used():
            if dimension not in cfg.fact(fname).dimensions:
                raise ConfigError(f"KPI '{kpi.id}': fact '{fname}' has no dimension '{dimension}'")
    keys = ["period_start"] + (["member"] if dimension else [])

    if kpi.is_ratio:
        parts = []
        for name, agg in (("numerator", kpi.numerator), ("denominator", kpi.denominator)):
            fact = agg.fact or kpi.fact
            wheres = [kpi.where if fact == kpi.fact else None, agg.where]
            part = _aggregate(con, cfg, kpi, fact, agg.expression, wheres, freq, dimension)
            parts.append(part.rename(columns={"v": name}))
        df = parts[0].merge(parts[1], on=keys, how="outer")
    else:
        df = _aggregate(con, cfg, kpi, kpi.fact, kpi.expression, [kpi.where], freq, dimension)
        df = df.rename(columns={"v": "value"})
        df["numerator"] = np.nan
        df["denominator"] = np.nan

    cov = kpi_coverage(con, cfg, kpi)
    s = cfg.fiscal_year_start_month
    first = period_start(cov.start, freq, s)
    spine = []
    p = first
    while p <= cov.end:
        spine.append(p)
        p = p + _length(freq)
    if dimension:
        members = sorted(df["member"].dropna().unique()) if len(df) else []
        index = pd.MultiIndex.from_product([spine, members], names=keys)
    else:
        index = pd.Index(spine, name="period_start")
    df = df.set_index(keys).reindex(index).reset_index()
    # No rows in a period means zero of something countable, and unknown otherwise.
    if kpi.unit == "count" and not kpi.is_ratio:
        df["value"] = df["value"].fillna(0.0)
    if kpi.is_ratio:
        df[["numerator", "denominator"]] = df[["numerator", "denominator"]].fillna(0.0)
        den = df["denominator"].where(df["denominator"] != 0)
        df["value"] = df["numerator"] / den

    # Dates and labels depend only on the period, so work them out once per
    # period: a drill-down by 700 services repeats each period 700 times.
    df["period_end"] = df["period_start"].map({x: period_end(x, freq) for x in spine})
    df["period_label"] = df["period_start"].map({x: period_label(x, freq, s) for x in spine})
    df["complete"] = (df["period_start"] >= cov.start) & (df["period_end"] <= cov.end)
    df["mature"] = df["period_end"] + pd.Timedelta(days=kpi.maturity_days) <= cov.end
    df["reportable"] = df["complete"] & df["mature"] & df["value"].notna()
    df["status"] = [target_status(kpi, v) for v in df["value"]]
    cols = [
        *keys,
        *("period_end", "period_label", "value", "numerator", "denominator"),
        *("complete", "mature", "reportable", "status"),
    ]
    return df[cols].sort_values(keys).reset_index(drop=True)


def target_status(kpi: KPI, value) -> str:
    if kpi.target is None or value is None or (isinstance(value, float) and math.isnan(value)):
        return "no target"
    if kpi.direction == "neutral":
        return "met" if abs(value - kpi.target) <= kpi.target_tolerance else "not met"
    gap = value - kpi.target if kpi.direction == "higher_is_better" else kpi.target - value
    if gap >= 0:
        return "met"
    return "near" if gap >= -kpi.target_tolerance else "not met"


# --------------------------------------------------------------------------
# Trend, seasonality and anomalies
# --------------------------------------------------------------------------


def _robust_z(r: np.ndarray) -> np.ndarray:
    med = np.nanmedian(r)
    mad = np.nanmedian(np.abs(r - med))
    if not mad or not np.isfinite(mad):
        return np.zeros_like(r)
    return 0.6745 * (r - med) / mad


def _scaler(w: pd.DataFrame) -> np.ndarray:
    """Weights that put the remainders of a ratio on one footing.

    A ratio from a small period (a weekend, a holiday) is noisier than one from
    a busy period. Scaling each remainder by the square root of its denominator,
    as a Laney p' chart does, stops a quiet day being flagged just for noise.
    """
    den = w["denominator"].to_numpy(float)
    if np.isfinite(den).all() and (den > 0).all():
        return np.sqrt(den / np.median(den))
    return np.ones(len(w))


def _stl_with_outliers(y: np.ndarray, period: int, scale: np.ndarray, usable: np.ndarray):
    """STL that sets aside outliers one at a time before they distort the fit.

    Plain STL lets a one-off drop pull down that month's seasonal estimate, so
    the same month in other years then looks unusually high (an echo). Robust
    STL resists the drop but its remainder is heavy-tailed, so it flags many
    clean points. So the remainder comes from plain STL, and the most extreme
    value beyond the threshold is replaced by the robust fit's value for that
    period (which the outlier did not distort) before refitting, until none is
    left, in the spirit of the extreme-value replacement in X-11. On simulated
    monthly series (scripts/check_methods.py) this flagged 0.4% of periods
    when nothing was wrong, found 96% of 6-standard-deviation outliers and all
    8-standard-deviation ones, and left an echo in another year in 1 to 2% of
    series.
    """
    from statsmodels.tsa.seasonal import STL

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        robust = STL(y, period=period, robust=True).fit()
    replacement = np.asarray(robust.trend) + np.asarray(robust.seasonal)
    work = y.copy()
    flagged: list[int] = []
    for _ in range(max(1, math.ceil(0.05 * len(y)))):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            fit = STL(work, period=period).fit()
        fitted = np.asarray(fit.trend) + np.asarray(fit.seasonal)
        z = np.abs(_robust_z((y - fitted) * scale))
        z[flagged] = 0
        z[~usable] = 0
        i = int(np.argmax(z))
        if z[i] <= ANOMALY_Z:
            break
        flagged.append(i)
        work[i] = replacement[i]
    else:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            fit = STL(work, period=period).fit()
    return fit, work, sorted(flagged)


def analyse(series: pd.DataFrame, freq: str, fiscal_start_month: int = 4) -> dict:
    """Seasonality, trend and anomalies over the reportable periods of a series."""
    out = {
        "points": int(series["reportable"].sum()),
        "seasonality": {"estimated": False},
        "trend": {"estimated": False},
        "anomalies": [],
        "components": pd.DataFrame(),
    }
    rep = series[series["reportable"]]
    if len(rep) < MIN_TREND_POINTS:
        out["trend"]["reason"] = f"needs at least {MIN_TREND_POINTS} reportable periods"
        return out
    first, last = rep["period_start"].min(), rep["period_start"].max()
    w = series[(series["period_start"] >= first) & (series["period_start"] <= last)]
    w = w.sort_values("period_start").reset_index(drop=True)
    observed = w["reportable"].to_numpy()
    if (~observed).sum() > 0.1 * len(w):
        out["trend"]["reason"] = "too many periods without a value"
        return out
    # STL needs evenly spaced values, so the odd missing period is interpolated
    # for the decomposition only; it is never reported or flagged.
    y = w["value"].where(w["reportable"]).interpolate(limit_direction="both").to_numpy(float)
    x = np.arange(len(y), dtype=float)
    scale = _scaler(w)
    period = SEASON_LENGTH.get(freq)
    seasonal = np.zeros_like(y)
    if period and len(y) >= 2 * period + 1:
        out["anomaly_method"] = "stl"
        fit, work, flagged = _stl_with_outliers(y, period, scale, observed)
        seasonal, trend = np.asarray(fit.seasonal), np.asarray(fit.trend)
        resid = y - trend - seasonal
        clean_resid = work - trend - seasonal
        strength = max(0.0, 1 - np.var(clean_resid) / np.var(seasonal + clean_resid))
        positions = [season_position(p, freq, fiscal_start_month) for p in w["period_start"]]
        by_pos = pd.Series(seasonal).groupby(positions).mean()
        # STL finds some seasonal shape even in noise, so the pattern is only
        # reported when it passes the F-test for stable seasonality used in
        # X-11 and X-13ARIMA-SEATS: a one-way ANOVA of the detrended values by
        # position in the cycle, at the 0.1% level. On five years of simulated
        # monthly noise it reported a season 1.5% of the time; a Kruskal-Wallis
        # test never did, but it found a real cycle of one noise standard
        # deviation half as often (32% against 67%; scripts/check_methods.py).
        detrended = pd.Series(work - trend)
        groups = [g.to_numpy() for _, g in detrended.groupby(positions)]
        season_p = float(stats.f_oneway(*groups).pvalue)
        label = "strong" if strength >= 0.6 else "moderate" if strength >= 0.3 else "weak"
        out["seasonality"] = {
            "estimated": True,
            "strength": float(strength),
            "p_value": season_p,
            "label": label if season_p < SEASON_ALPHA else "not significant",
            "peak": str(by_pos.idxmax()),
            "trough": str(by_pos.idxmin()),
            "cycle": "week" if freq == "day" else "year",
        }
        z = _robust_z(resid * scale)
    elif period:
        # Under two full cycles a seasonal peak cannot be told from an unusual
        # period, so nothing is flagged rather than flagging every summer.
        out["anomaly_method"] = "none"
        resid = np.full(len(y), np.nan)
        z = np.full(len(y), np.nan)
        flagged = []
        out["seasonality"]["reason"] = f"needs at least {2 * period + 1} reportable periods"
    else:
        # Yearly series have no season: compare each year with the median of
        # up to two years either side, leaving the year itself out so that a
        # smooth series does not collapse the yardstick to zero.
        out["anomaly_method"] = "neighbours"
        ref = np.array(
            [np.median(np.r_[y[max(0, i - 2) : i], y[i + 1 : i + 3]]) for i in range(len(y))]
        )
        resid = y - ref
        z = _robust_z(resid * scale)
        flagged = [int(i) for i in np.flatnonzero(np.abs(z) > ANOMALY_Z) if observed[i]]
        out["seasonality"]["reason"] = "not applicable"

    adjusted = y - seasonal
    slope, _, lo, hi = stats.theilslopes(adjusted, x, alpha=0.95)
    tau, p = stats.kendalltau(x, adjusted)
    ppy = PERIODS_PER_YEAR[freq]
    direction = "flat"
    if p < TREND_ALPHA and slope != 0:
        direction = "rising" if slope > 0 else "falling"
    mean = float(np.mean(y))
    out["trend"] = {
        "estimated": True,
        "slope_per_period": float(slope),
        "slope_per_year": float(slope * ppy),
        "slope_per_year_low": float(lo * ppy),
        "slope_per_year_high": float(hi * ppy),
        "relative_per_year": float(slope * ppy / mean) if mean else None,
        "kendall_tau": float(tau),
        "p_value": float(p),
        "direction": direction,
        "first_period": str(w["period_label"].iloc[0]),
        "last_period": str(w["period_label"].iloc[-1]),
        "seasonally_adjusted": bool(out["seasonality"]["estimated"]),
    }
    anomaly = np.zeros(len(y), dtype=bool)
    anomaly[list(flagged)] = True
    out["components"] = pd.DataFrame(
        {
            "period_start": w["period_start"],
            "seasonal": seasonal,
            "adjusted": adjusted,
            "resid": resid,
            "z": z,
            "anomaly": anomaly,
        }
    )
    for i in flagged:
        out["anomalies"].append(
            {
                "period_start": str(pd.Timestamp(w["period_start"].iloc[i]).date()),
                "period_label": str(w["period_label"].iloc[i]),
                "value": float(w["value"].iloc[i]),
                "z": float(z[i]),
                "direction": "high" if z[i] > 0 else "low",
            }
        )
    return out


# --------------------------------------------------------------------------
# Words
# --------------------------------------------------------------------------


def decimals(kpi: KPI) -> int:
    return kpi.decimals if kpi.decimals is not None else DEFAULT_DECIMALS[kpi.unit]


def fmt_value(kpi: KPI, v) -> str:
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "n/a"
    d = decimals(kpi)
    if kpi.unit == "percent":
        return f"{v * 100:,.{d}f}%"
    if kpi.unit == "currency":
        return f"${v:,.{d}f}"
    if kpi.unit in UNIT_WORDS:
        return f"{v:,.{d}f} {UNIT_WORDS[kpi.unit]}"
    return f"{v:,.{d}f}"


def change_size(kpi: KPI, new: float, old: float) -> str | None:
    """How big a change is: '0.6 points' for shares, '$0.16 (2.4%)' otherwise."""
    diff = abs(new - old)
    d = decimals(kpi)
    if kpi.unit == "percent":
        pts = diff * 100
        return None if round(pts, d) == 0 else f"{pts:,.{d}f} points"
    if round(diff, d) == 0:
        return None
    absolute = fmt_value(kpi, diff)
    return f"{absolute} ({diff / abs(old) * 100:,.1f}%)" if old else absolute


def compare(kpi: KPI, new, old, ref_label: str) -> str | None:
    """'0.6 points higher than May 2026 (better)', or None if a value is missing."""
    if new is None or old is None or any(math.isnan(v) for v in (new, old)):
        return None
    size = change_size(kpi, new, old)
    if size is None:
        return f"the same as {ref_label}"
    verdict = ""
    if kpi.direction != "neutral":
        better = (new > old) == (kpi.direction == "higher_is_better")
        verdict = " (better)" if better else " (worse)"
    return f"{size} {'higher' if new > old else 'lower'} than {ref_label}{verdict}"


def _when(label: str, freq: str) -> str:
    return {"day": f"on {label}", "week": f"in the {label}"}.get(freq, f"in {label}")


def _ref(label: str, freq: str) -> str:
    return f"the {label}" if freq == "week" else label


def _status_phrase(kpi: KPI, status: str) -> str:
    if status == "no target":
        return ""
    target = fmt_value(kpi, kpi.target)
    note = " (illustrative)" if "illustrative" in kpi.target_note.lower() else ""
    return {
        "met": f", meeting the target{note} of {target}",
        "near": f", just short of the target{note} of {target}",
        "not met": f", short of the target{note} of {target}",
    }[status]


def _trend_sentence(kpi: KPI, trend: dict) -> str:
    if not trend.get("estimated"):
        return ""
    span = f"from {trend['first_period']} to {trend['last_period']}"
    if trend["direction"] == "flat":
        return f"There is no clear trend {span}."
    rate = trend["slope_per_year"]
    if kpi.unit == "percent":
        size = f"about {abs(rate) * 100:.1f} points a year"
    elif trend.get("relative_per_year") is not None:
        size = f"about {abs(trend['relative_per_year']) * 100:.1f}% a year"
    else:
        size = f"about {fmt_value(kpi, abs(rate))} a year"
    adj = " after allowing for the seasonal pattern" if trend["seasonally_adjusted"] else ""
    verdict = ""
    if kpi.direction != "neutral":
        good = (rate > 0) == (kpi.direction == "higher_is_better")
        verdict = " (improving)" if good else " (worsening)"
    return f"It has been {trend['direction']}{verdict} by {size} {span}{adj}."


def _season_sentence(season: dict) -> str:
    if not season.get("estimated") or season["label"] in ("weak", "not significant"):
        return ""
    if season["cycle"] == "week":
        where = f"highest on {season['peak']}s and lowest on {season['trough']}s"
    else:
        where = f"highest in {season['peak']} and lowest in {season['trough']}"
    return f"The {season['cycle']}ly pattern is {season['label']}: {where}."


def narrative(kpi: KPI, latest: dict | None, analysis: dict, freq: str) -> str:
    if latest is None:
        return f"{kpi.name}: no complete period to report yet."
    parts = [
        f"{kpi.name}: {fmt_value(kpi, latest['value'])} {_when(latest['period_label'], freq)}"
        f"{_status_phrase(kpi, latest['status'])}."
    ]
    changes = []
    for key in ("previous", "year_ago"):
        ref = latest.get(key)
        if ref is not None:
            text = compare(kpi, latest["value"], ref["value"], _ref(ref["period_label"], freq))
            if text:
                changes.append(text)
    if changes:
        parts.append("That is " + " and ".join(changes) + ".")
    trend_and_season = (
        _trend_sentence(kpi, analysis["trend"]),
        _season_sentence(analysis["seasonality"]),
    )
    parts += [sentence for sentence in trend_and_season if sentence]
    n = len(analysis["anomalies"])
    if n:
        last = analysis["anomalies"][-1]
        how = (
            "after allowing for trend and season"
            if analysis.get("anomaly_method") == "stl"
            else "against the periods around them"
        )
        parts.append(
            f"{n} period{'s' if n > 1 else ''} stood out as unusual {how}, most recently "
            f"{_ref(last['period_label'], freq)} ({fmt_value(kpi, last['value'])}, "
            f"unusually {last['direction']})."
        )
    return " ".join(parts)


# --------------------------------------------------------------------------
# All KPIs
# --------------------------------------------------------------------------


@dataclass
class KPIResult:
    kpi: KPI
    frequency: str
    series: pd.DataFrame
    latest: dict | None
    analysis: dict
    narrative: str
    by_dimension: dict[str, pd.DataFrame] = field(default_factory=dict)

    def summary(self) -> dict:
        a = {k: v for k, v in self.analysis.items() if k != "components"}
        k = self.kpi
        return {
            "id": k.id,
            "name": k.name,
            "group": k.group,
            "unit": k.unit,
            "direction": k.direction,
            "frequency": self.frequency,
            "target": k.target,
            "target_tolerance": k.target_tolerance,
            "target_note": k.target_note,
            "logic_model": k.logic_model,
            "plain_language": k.plain_language,
            "definition": k.definition,
            "formula": k.formula,
            "data_source": k.data_source,
            "owner": k.owner,
            "reporting": k.reporting,
            "dimensions": k.dimensions,
            "latest": self.latest,
            **a,
            "narrative": self.narrative,
        }


def _point(row) -> dict:
    return {
        "period_start": str(pd.Timestamp(row["period_start"]).date()),
        "period_label": row["period_label"],
        "value": float(row["value"]),
        "numerator": None if pd.isna(row["numerator"]) else float(row["numerator"]),
        "denominator": None if pd.isna(row["denominator"]) else float(row["denominator"]),
        "status": row["status"],
    }


def latest_point(series: pd.DataFrame, freq: str) -> dict | None:
    """The latest reportable period, with the period before it and a year before it."""
    rep = series[series["reportable"]]
    if rep.empty:
        return None
    last = rep.iloc[-1]
    out = _point(last)
    starts = list(rep["period_start"])
    for key, start in (
        ("previous", pd.Timestamp(last["period_start"]) - _length(freq)),
        ("year_ago", year_ago(last["period_start"], freq)),
    ):
        out[key] = _point(rep.iloc[starts.index(start)]) if start in starts else None
    provisional = series[series["complete"] & ~series["mature"] & series["value"].notna()]
    out["provisional_periods"] = [str(x) for x in provisional["period_label"]]
    return out


def compute_kpi(
    con, cfg: ProjectConfig, kpi: KPI, freq: str | None = None, with_dimensions: bool = True
) -> KPIResult:
    freq = freq or kpi.frequency
    series = compute_series(con, cfg, kpi, freq)
    analysis = analyse(series, freq, cfg.fiscal_year_start_month)
    comp = analysis["components"]
    if len(comp):
        series = series.merge(comp, on="period_start", how="left")
    else:
        for c in ("seasonal", "adjusted", "resid", "z"):
            series[c] = np.nan
        series["anomaly"] = False
    series["anomaly"] = series["anomaly"].fillna(False).astype(bool)
    latest = latest_point(series, freq)
    text = narrative(kpi, latest, analysis, freq)
    result = KPIResult(kpi, freq, series, latest, analysis, text)
    if with_dimensions:
        for dim in kpi.dimensions:
            result.by_dimension[dim] = compute_series(con, cfg, kpi, freq, dimension=dim)
    return result


def compute_all(con, cfg: ProjectConfig, kpis: KPIDictionary, log=print) -> list[KPIResult]:
    results = []
    for kpi in kpis.kpis:
        r = compute_kpi(con, cfg, kpi)
        results.append(r)
        shown = fmt_value(kpi, r.latest["value"]) if r.latest else "n/a"
        when = r.latest["period_label"] if r.latest else ""
        log(f"  {kpi.id}: {shown} {when}".rstrip())
    return results


def write_results(results: list[KPIResult], out_dir: Path) -> list[Path]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    values, dims = [], []
    for r in results:
        v = r.series.copy()
        v.insert(0, "kpi_id", r.kpi.id)
        v.insert(1, "frequency", r.frequency)
        values.append(v)
        for dim, d in r.by_dimension.items():
            d = d.copy()
            d.insert(0, "kpi_id", r.kpi.id)
            d.insert(1, "dimension", dim)
            dims.append(d)
    paths = []
    tables = {"kpi_values": values, "kpi_dimensions": dims}
    for name, frames in tables.items():
        df = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
        for fmt in ("parquet", "csv"):
            path = out_dir / f"{name}.{fmt}"
            if fmt == "parquet":
                df.to_parquet(path, index=False)
            else:
                df.to_csv(path, index=False)
            paths.append(path)
    summary = out_dir / "kpi_summary.json"
    summary.write_text(
        json.dumps([r.summary() for r in results], indent=2, default=str), encoding="utf-8"
    )
    paths.append(summary)
    return paths
