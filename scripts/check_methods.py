"""How often the KPI engine's flags are right, on series where the answer is known.

    python scripts/check_methods.py            # about a minute
    python scripts/check_methods.py --runs 100 # quicker, rougher

Simulates monthly KPI series like those in the demo (five years of trend,
a yearly cycle and noise) and runs them through metrics.analyse, the code
behind every trend, seasonality and anomaly statement in the outputs:

- false flags: the share of periods flagged as unusual when nothing is;
- detection: the share of single injected outliers, of a given size in
  noise standard deviations, that are flagged;
- echoes: flags in the same calendar month of other years, which appear
  when an outlier distorts that month's seasonal estimate;
- seasonality: how often a series is reported as seasonal, by the F-test
  the engine uses and, for comparison, a Kruskal-Wallis rank test on the
  same detrended values. On pure noise every report is a false alarm; with
  a real but weak yearly cycle, a report is what is wanted.

docs/methods.md quotes the output.
"""

from __future__ import annotations

import argparse

import numpy as np
import pandas as pd
from scipy import stats

from serviceperf import metrics

MONTHS = 60
NOISE = 10.0


def series(values: np.ndarray) -> pd.DataFrame:
    starts = pd.date_range("2021-01-01", periods=len(values), freq="MS")
    return pd.DataFrame(
        {
            "period_start": starts,
            "period_label": [metrics.period_label(s, "month") for s in starts],
            "value": values,
            "numerator": np.nan,
            "denominator": np.nan,
            "reportable": True,
        }
    )


def clean(rng: np.random.Generator) -> np.ndarray:
    t = np.arange(MONTHS)
    return 1000 + 2 * t + 100 * np.cos(2 * np.pi * (t - 6) / 12) + rng.normal(0, NOISE, MONTHS)


def flagged(values: np.ndarray) -> set[int]:
    a = metrics.analyse(series(values), "month")
    starts = list(pd.date_range("2021-01-01", periods=MONTHS, freq="MS").strftime("%Y-%m-%d"))
    return {starts.index(x["period_start"]) for x in a["anomalies"]}


def false_flags(runs: int, rng: np.random.Generator) -> float:
    hits = sum(len(flagged(clean(rng))) for _ in range(runs))
    return hits / (runs * MONTHS)


def detection(size: float, runs: int, rng: np.random.Generator) -> tuple[float, float]:
    found = echoes = 0
    for _ in range(runs):
        y = clean(rng)
        # An outlier in the middle year, low or high, away from the series ends.
        i = int(rng.integers(24, 36))
        y[i] += size * NOISE * rng.choice([-1, 1])
        f = flagged(y)
        found += i in f
        echoes += bool(f & {j for j in range(i % 12, MONTHS, 12) if j != i})
    return found / runs, echoes / runs


def seasonal_found(amplitude: float, runs: int, rng: np.random.Generator) -> tuple[float, float]:
    """Share of series reported seasonal, by the engine's F-test and by a rank test.

    `amplitude` is the size of the yearly cycle in noise standard deviations;
    0 is pure noise, where every report is a false alarm.
    """
    f_test = rank_test = 0
    t = np.arange(MONTHS)
    positions = t % 12
    for _ in range(runs):
        cycle = amplitude * NOISE * np.cos(2 * np.pi * (t - 6) / 12)
        y = 1000 + cycle + rng.normal(0, NOISE, MONTHS)
        a = metrics.analyse(series(y), "month")
        f_test += a["seasonality"]["label"] != "not significant"
        # The values the engine's F-test compares (each month less the STL
        # trend), compared by rank instead.
        c = a["components"]
        detrended = (c["seasonal"] + c["resid"]).to_numpy()
        groups = [detrended[positions == p] for p in range(12)]
        rank_test += stats.kruskal(*groups).pvalue < metrics.SEASON_ALPHA
    return f_test / runs, rank_test / runs


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--runs", type=int, default=400, help="simulated series per check")
    p.add_argument("--seed", type=int, default=2026)
    args = p.parse_args(argv)
    rng = np.random.default_rng(args.seed)
    print(f"{args.runs} simulated monthly series of {MONTHS} months per check (seed {args.seed})")
    print(f"- false flags on clean series: {false_flags(args.runs, rng):.2%} of periods")
    for size in (4, 6, 8):
        found, echo = detection(size, args.runs, rng)
        print(
            f"- outlier of {size} standard deviations: flagged in {found:.1%} of series; "
            f"an echo in another year in {echo:.1%}"
        )
    for amplitude in (0, 0.5, 1):
        f_rate, rank_rate = seasonal_found(amplitude, args.runs, rng)
        what = "pure noise" if amplitude == 0 else f"a yearly cycle of {amplitude} SD"
        print(
            f"- {what} reported as seasonal: {f_rate:.1%} with the F-test, "
            f"{rank_rate:.1%} with a Kruskal-Wallis test at the same level"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
