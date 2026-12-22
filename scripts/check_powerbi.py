"""Check that the Power BI export reproduces the KPIs, using the docs' DAX logic.

    python scripts/check_powerbi.py outputs/demo

docs/powerbi.md gives a DAX measure for each demo KPI. This script computes
the same thing from the exported Parquet files alone, in DuckDB, joining
facts to dimensions through their keys as Power BI's relationships would,
and compares every reportable period with kpi_values.parquet. A difference
means the export, or the measure as written, does not match the KPI.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import duckdb
import pandas as pd

# id: (fact, numerator, denominator or None, filter or None, period).
# Each line mirrors the DAX measure in docs/powerbi.md.
MEASURES = {
    "requests_311": ("requests_311", "sum(f.requests)", None, None, "month"),
    "requests_closed_30d": (
        "requests_311",
        "sum(f.closed_within_30_days)",
        "sum(f.requests)",
        "f.duplicates = 0",
        "month",
    ),
    "median_days_to_close": (
        "requests_311",
        "median(f.days_to_close)",
        None,
        "f.duplicates = 0 AND f.days_to_close IS NOT NULL",
        "month",
    ),
    "app_share": ("requests_311", "sum(f.app_requests)", "sum(f.requests)", None, "month"),
    "calls_offered": ("calls_311", "sum(f.offered)", None, "dir.direction = 'inbound'", "month"),
    "answer_rate": (
        "calls_311",
        "sum(f.answered)",
        "sum(f.offered)",
        "dir.direction = 'inbound'",
        "month",
    ),
    "abandon_rate": (
        "calls_311",
        "sum(f.abandoned)",
        "sum(f.offered)",
        "dir.direction = 'inbound'",
        "month",
    ),
    "average_speed_of_answer": (
        "calls_311",
        "sum(f.answer_wait_seconds)",
        "sum(f.answered)",
        "dir.direction = 'inbound'",
        "month",
    ),
    "alis_sessions": ("alis_traffic", "sum(f.sessions)", None, None, "fiscal_quarter"),
    "alis_alberta_share": (
        "alis_traffic",
        "sum(f.alberta_sessions)",
        "sum(f.sessions)",
        None,
        "fiscal_quarter",
    ),
    "alis_pages_per_session": (
        "alis_traffic",
        "sum(f.pageviews)",
        "sum(f.sessions)",
        None,
        "fiscal_quarter",
    ),
    "epermit_sessions": ("epermit_sessions", "count(*)", None, None, "month"),
    "epermit_completion_rate": (
        "epermit_sessions",
        "sum(f.completed)",
        "sum(f.started)",
        None,
        "month",
    ),
    "epermit_errors_per_start": (
        "epermit_sessions",
        "sum(f.errors)",
        "sum(f.started)",
        None,
        "month",
    ),
    "epermit_minutes_to_complete": (
        "epermit_sessions",
        "median(f.duration_seconds) / 60",
        None,
        "f.completed = 1",
        "month",
    ),
    "epermit_satisfaction": ("epermit_survey", "avg(f.satisfaction)", None, None, "month"),
}


def by_period(con, export: Path, fact: str, expr: str, where: str | None, period: str):
    group = (
        "date_trunc('month', d.date)"
        if period == "month"
        else "d.fiscal_year_start, d.fiscal_quarter"
    )
    joins = f"JOIN '{(export / 'dim_date.parquet').as_posix()}' d ON f.date_key = d.date_key"
    if "dir." in (where or ""):
        dim = (export / "dim_direction.parquet").as_posix()
        joins += f" JOIN '{dim}' dir ON f.direction_key = dir.direction_key"
    sql = (
        f"SELECT CAST(min(d.date) AS DATE) AS period_start, CAST({expr} AS DOUBLE) AS v "
        f"FROM '{(export / f'fact_{fact}.parquet').as_posix()}' f {joins} "
        f"WHERE {where or 'TRUE'} GROUP BY {group}"
    )
    out = con.sql(sql).df()
    if period == "month":
        out["period_start"] = pd.to_datetime(out["period_start"]).dt.to_period("M").dt.start_time
    return out.set_index(pd.to_datetime(out["period_start"]))["v"]


def recompute(con, export: Path, kpi_id: str) -> pd.Series:
    if kpi_id == "epermit_cost_per_completion":
        # Two facts meet through the date dimension, as in the DAX measure.
        cost = by_period(con, export, "epermit_costs", "sum(f.operating_cost)", None, "month")
        done = by_period(con, export, "epermit_sessions", "sum(f.completed)", None, "month")
        return cost / done
    fact, num, den, where, period = MEASURES[kpi_id]
    value = by_period(con, export, fact, num, where, period)
    if den:
        value = value / by_period(con, export, fact, den, where, period)
    return value


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("outputs", nargs="?", default="outputs/demo")
    out = Path(p.parse_args(argv).outputs)
    vals = pd.read_parquet(out / "kpi_values.parquet")
    vals = vals[vals["reportable"]]
    worst = 0.0
    with duckdb.connect() as con:
        for kpi_id in [*MEASURES, "epermit_cost_per_completion"]:
            expected = vals[vals["kpi_id"] == kpi_id].set_index("period_start")["value"]
            got = recompute(con, out / "export", kpi_id).reindex(expected.index)
            # A period the export cannot reproduce at all is the worst mismatch.
            missing = got.isna() & expected.notna()
            diff = float("inf") if missing.any() else (got - expected).abs().max()
            worst = max(worst, diff)
            print(f"{kpi_id:30s} {len(expected):4d} periods, largest difference {diff:.2e}")
    print(f"largest difference across all KPIs: {worst:.2e}")
    return 0 if worst < 1e-9 else 1


if __name__ == "__main__":
    raise SystemExit(main())
