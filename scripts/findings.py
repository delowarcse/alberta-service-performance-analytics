"""Print every number the README quotes about the real data.

    perf download
    perf synth
    perf run --config configs/full.yaml
    python scripts/findings.py outputs/full

The pipeline's own outputs hold most of the answers: kpi_summary.json has the
latest value, trend, seasonality and anomalies of each KPI, and
kpi_values.parquet and kpi_dimensions.parquet have every period. A few
findings need a different cut, such as whole years, so they add up those
periods or read the warehouse the pipeline built. The demo outputs work too,
but the 311 request counts there are estimates from a 5% sample.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import duckdb
import pandas as pd


def pct(x: float) -> str:
    return f"{x * 100:.1f}%"


def section(title: str) -> None:
    print(f"\n## {title}\n")


def latest(out: Path) -> None:
    section("Latest value of each KPI (kpi_summary.json)")
    for k in json.loads((out / "kpi_summary.json").read_text(encoding="utf-8")):
        print(f"- {k['narrative']}")


def run_log(out: Path) -> None:
    section("Run (run_log.jsonl)")
    lines = [ln for ln in (out / "run_log.jsonl").read_text(encoding="utf-8").splitlines() if ln]
    runs = [json.loads(ln) for ln in lines]
    run = [r for r in runs if r["command"] == "run"][-1]
    steps = ", ".join(f"{k} {v:.1f} s" for k, v in run["steps"].items())
    print(f"- perf run finished {run['finished_utc']} UTC in {run['seconds']:.1f} s ({steps})")


def quality(out: Path) -> None:
    section("Data quality (quality.json)")
    q = json.loads((out / "quality.json").read_text(encoding="utf-8"))
    counts = pd.Series([c["status"] for c in q["checks"]]).value_counts()
    print(f"- status {q['status']}: " + ", ".join(f"{n} {s}" for s, n in counts.items()))
    for c in q["checks"]:
        if c["status"] != "pass":
            what = c.get("description") or c["check"]
            print(
                f"- {c['status']}: {c['source']}: {what}: {c['failures']:,} of {c['rows']:,} "
                f"rows ({pct(c['failures'] / c['rows'])})"
            )


def channel_recode(dims: pd.DataFrame) -> None:
    section("311 requests by channel, 2024 (kpi_dimensions.parquet)")
    ch = dims[(dims.kpi_id == "requests_311") & (dims.dimension == "channel")]
    t = ch.pivot_table(index="period_start", columns="member", values="value").fillna(0)
    t = t.loc["2024-03-01":"2024-11-01"]
    t["Phone + Other"] = t["Phone"] + t["Other"]
    t.index = t.index.strftime("%b %Y")
    print(t.round(0).astype(int).to_string())


def agency_renames(dims: pd.DataFrame) -> None:
    section("Agency names last used in May 2023 (kpi_dimensions.parquet)")
    ag = dims[(dims.kpi_id == "requests_311") & (dims.dimension == "agency") & (dims.value > 0)]
    last = ag.groupby("member").period_start.max()
    first = ag.groupby("member").period_start.min()
    ended = last[(last == "2023-05-01") & (first == "2023-01-01")].index
    total = ag[ag.member.isin(ended)].value.sum()
    print(
        f"- {len(ended)} agency names, with {total:,.0f} requests between them, stop after May 2023"
    )
    t = ag.pivot_table(index="member", columns="period_start", values="value").fillna(0)
    pairs = [
        ("UEP - Waste and Recycling Services", "OS - Waste and Recycling Services"),
        ("UEP - Water Services", "OS - Water Services"),
        ("TRAN - Calgary Transit", "OS - Calgary Transit"),
    ]
    months = [c for c in t.columns if pd.Timestamp("2023-03-01") <= c <= pd.Timestamp("2023-06-01")]
    for old, new in pairs:
        cells = ", ".join(
            f"{c:%b}: {t.at[old, c]:,.0f} old / {t.at[new, c]:,.0f} new" for c in months
        )
        print(f"- {old} -> {new}: {cells}")


def closure_by_year(vals: pd.DataFrame) -> None:
    section("311 requests closed within 30 days, by calendar year (kpi_values.parquet)")
    # Only months the KPI reports: a month counts once it has had 30 days to close.
    k = vals[(vals.kpi_id == "requests_closed_30d") & vals.reportable]
    by_year = k.groupby(k.period_start.dt.year)[["numerator", "denominator"]].sum()
    months = k.groupby(k.period_start.dt.year).period_label.agg(["first", "last"])
    for year, r in by_year.iterrows():
        span = f"{months.at[year, 'first']} to {months.at[year, 'last']}"
        print(
            f"- {year} ({span}): {pct(r.numerator / r.denominator)} of "
            f"{r.denominator:,.0f} non-duplicate requests closed within 30 days"
        )


def calls_2026(vals: pd.DataFrame) -> None:
    section("311 contact centre by month (kpi_values.parquet)")
    ids = ["calls_offered", "answer_rate", "abandon_rate", "average_speed_of_answer"]
    t = vals[vals.kpi_id.isin(ids) & vals.reportable].pivot_table(
        index="period_start", columns="kpi_id", values="value"
    )[ids]
    t.index = t.index.strftime("%b %Y")
    shown = pd.DataFrame(
        {
            "offered": t.calls_offered.map("{:,.0f}".format),
            "answered": t.answer_rate.map(pct),
            "abandoned": t.abandon_rate.map(pct),
            "speed of answer (s)": t.average_speed_of_answer.round(0).astype(int),
        }
    )
    print(shown.to_string())


def alis_by_year(con) -> None:
    section("alis.alberta.ca by fiscal year (warehouse)")
    df = con.sql(
        """
        SELECT d.fiscal_year, count(*) AS quarters, sum(sessions) AS sessions,
               sum(alberta_sessions) / sum(sessions) AS alberta,
               sum(international_sessions) / sum(sessions) AS international,
               sum(pageviews) / sum(sessions) AS pages_per_session
        FROM fact_alis_traffic f JOIN dim_date d USING (date_key)
        GROUP BY 1 ORDER BY 1
        """
    ).df()
    for r in df.itertuples():
        print(
            f"- {r.fiscal_year} ({r.quarters} quarters): {r.sessions:,.0f} sessions, "
            f"{pct(r.alberta)} from Alberta, {pct(r.international)} international, "
            f"{r.pages_per_session:.2f} pages per session"
        )


def impact_and_feedback(out: Path) -> None:
    section("Release impact (impact.json)")
    for imp in json.loads((out / "impact.json").read_text(encoding="utf-8")):
        print(f"- {imp['name']}: {imp['narrative']}")
        sim = imp.get("simulation")
        if not sim:
            continue
        print(f"- re-run on {sim['simulations']} fresh draws (true effect {sim['true_effect']}):")
        for name, m in sim["methods"].items():
            print(
                f"  - {name}: coverage {pct(m['coverage'])}, bias {m['bias'] * 100:+.2f} points, "
                f"mean interval width {m['mean_ci_width'] * 100:.2f} points, "
                f"RMSE {m['rmse'] * 100:.2f} points"
            )
    path = out / "feedback.json"
    if not path.exists():
        return
    fb = json.loads(path.read_text(encoding="utf-8"))
    section("Feedback themes (feedback.json)")
    print(f"- {fb['narrative']}")
    ev = fb.get("evaluation")
    if ev:
        print(
            f"- homogeneity {ev['homogeneity']:.3f}, completeness {ev['completeness']:.3f}, "
            f"adjusted Rand index {ev['adjusted_rand_index']:.3f}"
        )
        by_k = ", ".join(f"{k}: {v:.3f}" for k, v in ev["adjusted_rand_index_by_k"].items())
        print(f"- adjusted Rand index at each number of themes: {by_k}")
    gaps = fb["selection"]["gaps"]
    print(f"- n_themes: auto would choose {max(gaps, key=gaps.get)} (the largest gap in the tree)")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("outputs", nargs="?", default="outputs/full", help="a perf run output folder")
    out = Path(p.parse_args(argv).outputs)
    vals = pd.read_parquet(out / "kpi_values.parquet")
    dims = pd.read_parquet(out / "kpi_dimensions.parquet")
    print(f"# Findings from {out.as_posix()}")
    run_log(out)
    latest(out)
    quality(out)
    channel_recode(dims)
    agency_renames(dims)
    calls_2026(vals)
    closure_by_year(vals)
    with duckdb.connect(str(out / "warehouse.duckdb"), read_only=True) as con:
        alis_by_year(con)
    impact_and_feedback(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
