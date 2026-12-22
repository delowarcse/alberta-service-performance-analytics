"""The Streamlit dashboard, started by `perf dashboard`.

It only reads what `perf run` wrote (see data.py), so every number on screen
can be found in the output folder, the Power BI export and the README. Each
chart has a table view under it and a plain-language reading beside it.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

from serviceperf.dashboard import charts, data
from serviceperf.dashboard.theme import palette
from serviceperf.metrics import fmt_value

STAGES = {
    "input": ("Inputs", "What the service spends: staff, money, systems."),
    "activity": ("Activities", "What the service does with them."),
    "output": ("Outputs", "What it delivers: requests handled, calls answered, sessions."),
    "outcome": ("Outcomes", "What changes for the people served: speed, success, satisfaction."),
}
RANGES = {"All periods": None, "Last 3 years": 36, "Last 12 months": 12}

_PATH: Path | None = None


def config_path(argv: list[str] | None = None) -> Path:
    """The config named after `--` on the streamlit command line, as perf dashboard passes it."""
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--config")
    args, _ = parser.parse_known_args(sys.argv[1:] if argv is None else argv)
    if args.config:
        return Path(args.config)
    for candidate in (Path("project.yaml"), Path("configs/demo.yaml")):
        if candidate.exists():
            return candidate
    raise FileNotFoundError("No config found: start the dashboard with perf dashboard --config")


@st.cache_resource(show_spinner="Loading the results", max_entries=2)
def _load(path: str, stamp: float) -> data.Outputs:
    # The stamp is the time of the last run, so a new run replaces the cached copy.
    return data.load(Path(path))


def _ctx():
    out = _load(str(_PATH), data.stamp(_PATH))
    return out, palette(st.context.theme.type)


def _md(text: str) -> str:
    """Narratives are plain text: keep $ and * from turning into maths or emphasis."""
    for ch in ("\\", "$", "*", "_", "`", "~"):
        text = text.replace(ch, "\\" + ch)
    return text


def _plain(text: str) -> None:
    with st.container(border=True):
        st.markdown(f"**In plain language**  \n{_md(text)}")


def _table(df: pd.DataFrame, label: str = "Table view") -> None:
    with st.expander(label):
        st.dataframe(df, hide_index=True, width="stretch")


def _chart(chart) -> None:
    st.altair_chart(chart, theme=None, width="stretch")


def _missing(what: str, how: str) -> None:
    st.info(f"{what} is not part of this run. {how}", icon=":material/info:")


# --------------------------------------------------------------------------
# Pages
# --------------------------------------------------------------------------


def overview() -> None:
    out, pal = _ctx()
    st.title(out.cfg.project)
    if out.cfg.description:
        st.caption(out.cfg.description)
    st.html(charts.status_row(charts.status_counts(out.summary), pal))
    caption = "Each card shows the latest reported period, the change on the period before, "
    caption += "the last 12 periods and the status against the KPI's target."
    caption += _illustrative([k for k in out.kpis.kpis if k.target is not None])
    st.caption(caption)
    _plain(charts.overview_sentence(out.summary, out.kpis))
    for group, items in out.groups().items():
        st.subheader(group)
        cards = []
        for s in items:
            kpi = out.kpi(s["id"])
            series = out.series(s["id"])
            cards.append(charts.kpi_card(s, kpi, series.loc[series["reportable"], "value"], pal))
        st.html(charts.card_grid(cards, pal))
    _table(charts.overview_table(out.summary, out.kpis), "Table view of every KPI")


def _illustrative(with_target) -> str:
    flagged = [k for k in with_target if "illustrative" in k.target_note.lower()]
    if not flagged:
        return ""
    if len(flagged) == len(with_target):
        return " The targets are illustrative: examples of a service standard, not commitments."
    return " Some targets are illustrative, not commitments: the KPI dictionary says which."


def _kpi_picker(out: data.Outputs, ids: list[str], key: str, label: str = "KPI") -> str:
    """Pick a KPI. A ?kpi= link opens on that KPI, and the choice carries across pages."""
    names = {s["id"]: s["name"] for s in out.summary}
    wanted = st.query_params.get("kpi") or st.session_state.get("kpi")
    index = ids.index(wanted) if wanted in ids else 0
    choice = st.selectbox(label, ids, index=index, format_func=names.get, key=key)
    st.session_state["kpi"] = choice
    st.query_params["kpi"] = choice
    return choice


def trends() -> None:
    out, pal = _ctx()
    st.title("Trends")
    left, right = st.columns([3, 2])
    with left:
        kpi_id = _kpi_picker(out, [s["id"] for s in out.summary], "trend_kpi")
    with right:
        span = st.segmented_control("Time range", list(RANGES), default="All periods")
    kpi, summary = out.kpi(kpi_id), out.summary_of(kpi_id)
    series = out.series(kpi_id)
    months = RANGES.get(span or "All periods")
    if months and len(series):
        start = series["period_start"].max() - pd.DateOffset(months=months - 1)
        series = series[series["period_start"] >= start]
    st.subheader(kpi.name)
    st.caption(kpi.plain_language)
    if charts.trend_frame(series, kpi).empty:
        _missing("A complete period in this range", "Choose a longer time range.")
        return
    _chart(charts.trend_chart(series, kpi, pal))
    notes = []
    if (series["complete"] & ~series["reportable"] & series["value"].notna()).any():
        notes.append("The dashed end marks periods that are complete but still maturing.")
    if series["anomaly"].any():
        notes.append("A ringed point is unusual for its time of year.")
    if kpi.target is not None and kpi.target_note:
        notes.append(f"Target: {kpi.target_note}")
    st.caption(" ".join(notes))
    _plain(summary["narrative"])
    _table(charts.trend_table(series, kpi))
    with st.expander("How the trend and the flags are worked out"):
        st.markdown(_how_trend(summary))


def _how_trend(summary: dict) -> str:
    trend = summary.get("trend") or {}
    season = summary.get("seasonality") or {}
    lines = []
    if trend.get("estimated"):
        lines.append(
            f"- Trend: Kendall's tau {trend['kendall_tau']:.2f} (p {trend['p_value']:.3g}) "
            "with a Theil-Sen slope"
            + (", after removing the seasonal pattern" if trend["seasonally_adjusted"] else "")
            + "."
        )
    else:
        lines.append(f"- Trend: not estimated ({trend.get('reason', 'too few periods')}).")
    if season.get("estimated"):
        lines.append(
            f"- Seasonality: strength {season['strength']:.2f}, {season['label']} "
            f"(p {season['p_value']:.3g})."
        )
    else:
        lines.append(f"- Seasonality: not estimated ({season.get('reason', 'too few periods')}).")
    method = summary.get("anomaly_method", "")
    lines.append(
        f"- Flags ({method}): a period is flagged when it sits more than 3.5 robust standard "
        "deviations from what the trend and the seasonal pattern predict."
    )
    lines.append(
        f"- {summary['points']} reported periods. Definition: {summary['definition']} "
        f"Formula: {summary['formula']}."
    )
    return _md("\n".join(lines))


def drill_down() -> None:
    out, pal = _ctx()
    st.title("Drill-down")
    drills = out.drill_downs()
    if not drills:
        _missing("No KPI is broken down by a dimension", "Add dimensions to a KPI in kpis.yaml.")
        return
    ids = [s["id"] for s in out.summary if s["id"] in drills]
    a, b, c = st.columns([3, 2, 2])
    with a:
        kpi_id = _kpi_picker(out, ids, "drill_kpi")
    with b:
        dims = drills[kpi_id]
        dimension = st.selectbox(
            "Broken down by", dims, format_func=lambda d: d.replace("_", " ").capitalize()
        )
    kpi = out.kpi(kpi_id)
    # A drill-down is mostly for finding problems, so a KPI with a better
    # direction opens on its worst performers.
    low_is_worst = charts.worst_first(kpi)
    options = (
        ["Highest first", "Lowest first"] if low_is_worst is None else ["Worst first", "Best first"]
    )
    with c:
        order = st.segmented_control("Show", options, default=options[0]) or options[0]
    ranked, label, dropped = charts.latest_by_member(out.dimensions, kpi_id, dimension)
    if label is None:
        _missing("No reported period", "The breakdown has no complete, mature period yet.")
        return
    if low_is_worst is None:
        ascending = order == "Lowest first"
    else:
        # Worst first lists low values first when higher is better, high values otherwise.
        ascending = (order == "Worst first") == low_is_worst
    shown = charts.order_members(ranked, ascending).head(15)
    noun = dimension.replace("_", " ")
    st.subheader(f"{kpi.name} by {noun}, {label}")
    more = f" ({len(shown)} of {len(ranked)} shown)" if len(ranked) > len(shown) else ""
    st.caption(f"{order}{more}. Equal values are ordered by volume.")
    _chart(charts.ranked_bars(shown, kpi, pal))
    _plain(charts.drill_sentence(ranked, kpi, dimension, label, dropped))
    table = pd.DataFrame(
        {
            noun.capitalize(): ranked["member"],
            kpi.name: [fmt_value(kpi, v) for v in ranked["value"]],
        }
    )
    if ranked["denominator"].notna().any():
        table["Cases"] = ranked["denominator"].map(lambda v: f"{v:,.0f}")
    _table(table)
    size = "denominator" if ranked["denominator"].notna().any() else "value"
    largest = list(ranked.sort_values(size, ascending=False)["member"].head(6))
    if largest:
        st.subheader(f"The {len(largest)} largest by volume, over time")
        st.caption("One panel each, on a shared scale, so the panels can be compared.")
        _chart(charts.member_trends(out.dimensions, kpi, dimension, largest, pal))


def release_impact() -> None:
    out, pal = _ctx()
    st.title("Release impact")
    if not out.impacts:
        _missing("A release impact analysis", "Add an impact section to the project config.")
        return
    names = [r["name"] for r in out.impacts]
    i = names.index(st.selectbox("Release", names)) if len(names) > 1 else 0
    imp, series = out.impacts[i], out.impact_series[i]
    st.subheader(imp["name"])
    if imp.get("description"):
        st.caption(imp["description"])
    _plain(imp["narrative"])

    step = charts.its_step(imp)
    st.subheader(f"Before and after the release, {step} by {step}")
    st.html(charts.its_legend(pal, step))
    _chart(charts.its_chart(series, imp, pal))
    its = imp["methods"]["interrupted time series"]
    caption = (
        f"Interrupted time series over {its['periods_before']} {step}s before and "
        f"{its['periods_after']} after the release, each weighted by its number of cases."
    )
    if imp.get("excluded"):
        why = "ran the A/B test" if imp.get("experiment") else "are set aside in the config"
        caption += f" The shaded {step}s {why}, so they belong to neither side."
    st.caption(caption)
    frame = charts.its_frame(series, imp)
    _table(
        pd.DataFrame(
            {
                "Week starting" if step == "week" else "Day": frame["date"].dt.strftime("%Y-%m-%d"),
                "Observed": frame["observed_shown"],
                "Fitted": frame["fitted_shown"],
                "Projected without the release": frame["projected_shown"],
                "Cases": frame["trials_shown"],
            }
        )
    )

    st.subheader("Three ways to measure the same change")
    _chart(charts.forest_chart(imp, pal))
    st.caption(
        "Each dot is a method's estimate and its line the interval. The A/B test compares "
        "randomised groups; the time series allows for the trend before the release; "
        "the plain before-and-after comparison allows for neither."
    )
    _table(charts.method_table(imp))
    ab = imp["methods"].get("A/B test")
    if ab:
        st.subheader("The A/B test")
        cols = st.columns(4)
        cols[0].metric("Old version", f"{ab['control']['rate'] * 100:.1f}%")
        cols[1].metric("New version", f"{ab['treatment']['rate'] * 100:.1f}%")
        cases = ab["control"]["trials"] + ab["treatment"]["trials"]
        cols[2].metric("Cases in the test", f"{cases:,.0f}")
        mde = ab["minimum_detectable_effect"] * 100
        cols[3].metric("Smallest detectable effect", f"{mde:.1f} pts")
        split = "as planned" if ab["sample_ratio_ok"] else "NOT as planned: check the assignment"
        st.caption(
            f"Power {ab['power']:.0%} at alpha {ab['alpha']}. The traffic split was {split} "
            f"(sample ratio check p = {ab['sample_ratio_p_value']:.3f})."
        )
    sim = charts.simulation_table(imp)
    if sim is not None:
        st.subheader("Do the methods find a known effect?")
        n = imp["simulation"]["simulations"]
        st.caption(
            f"Each method was re-run on {n} synthetic datasets with the same known effect. "
            "Coverage is how often its 95% interval contained the truth: close to 95% means "
            "the intervals can be trusted."
        )
        st.dataframe(sim, hide_index=True, width="stretch")


def feedback() -> None:
    out, pal = _ctx()
    st.title("Feedback themes")
    fb = out.feedback
    if not fb:
        _missing("Feedback analysis", "Add a feedback section to the project config.")
        return
    source = next((x for x in out.cfg.sources if x.name == fb["source"]), None)
    where = source.description if source and source.description else fb["source"]
    st.caption(
        f"{fb['comments']:,} comments, grouped by the words they share. Source: {where}. "
        "Emails, phone numbers, postal codes and long numbers are masked before anything else."
    )
    _plain(fb["narrative"])

    st.subheader("Themes, largest first")
    _chart(charts.theme_bars(fb, pal))
    themes = charts.theme_frame(fb).sort_values("share", ascending=False)
    _table(
        pd.DataFrame(
            {
                "Theme": themes["label"],
                "Comments": themes["comments_shown"],
                "Share": themes["shown"],
                "Distinct wordings": themes["distinct"],
                "Top terms": themes["terms"].map(lambda t: ", ".join(t[:6])),
            }
        )
    )
    names = charts.theme_names(fb)
    with st.expander("Example comments for each theme"):
        for t in fb["themes"]:
            st.markdown(f"**{_md(names[t['theme']])}**")
            if t.get("summary"):
                st.caption(t["summary"])
            for example in t["examples"]:
                st.markdown(f"- {_md(example)}")

    if fb.get("groups"):
        g = fb["groups"]
        first, second = g["order"]
        st.subheader(f"How the themes shifted: {first} against {second}")
        _chart(charts.dumbbell(fb, pal))
        verdict = (
            "The mix of themes differs by more than chance"
            if g["p_value"] < g["alpha"]
            else "The mix of themes differs by no more than chance"
        )
        p = "p < 0.001" if g["p_value"] < 0.001 else f"p = {g['p_value']:.3f}"
        st.caption(f"{verdict} (chi-square {g['chi_square']:.1f}, df {g['dof']}, {p}).")
        _table(charts.group_table(fb))

    if out.feedback_monthly is not None:
        st.subheader("Each theme's share by month")
        _chart(charts.monthly_themes(out.feedback_monthly, fb, pal))
        m = out.feedback_monthly.copy()
        m["share"] = m["share"].map(lambda v: f"{v * 100:.1f}%")
        _table(m.rename(columns={"month": "Month", "label": "Theme", "comments": "Comments"}))

    ev = fb.get("evaluation")
    if ev:
        st.subheader("Does the grouping find the planted themes?")
        cols = st.columns(4)
        cols[0].metric("Adjusted Rand index", f"{ev['adjusted_rand_index']:.3f}")
        cols[1].metric("Homogeneity", f"{ev['homogeneity']:.3f}")
        cols[2].metric("Completeness", f"{ev['completeness']:.3f}")
        cols[3].metric("Themes recovered", f"{ev['recovered']} of {ev['true_themes']}")
        st.caption(
            "The synthetic comments were written from known themes, so the grouping can be "
            "scored: 1.0 is a perfect match and 0 is no better than chance."
        )
        by_k = ev.get("adjusted_rand_index_by_k")
        if by_k:
            _table(
                pd.DataFrame(
                    {"Themes asked for": list(by_k), "Adjusted Rand index": list(by_k.values())}
                ),
                "Score for each number of themes",
            )
    st.caption(_naming(fb["summarizer"]))


def _naming(summarizer: dict) -> str:
    if summarizer.get("used"):
        return (
            f"Theme names and summaries were written by {summarizer['model']} from each "
            "theme's top words and example comments. The words themselves are in the table view."
        )
    reason = summarizer.get("reason", "")
    text = "Theme names are each theme's most distinctive words."
    if reason.startswith("off"):
        return text + " An optional summarizer can name them in plain words; see the docs."
    return text + f" The optional summarizer was on but not used ({reason})."


def data_quality() -> None:
    out, pal = _ctx()
    st.title("Data quality")
    q = out.quality
    if not q:
        _missing("The data quality report", "Run perf validate.")
        return
    checks = q["checks"]
    counts = {s: sum(c["status"] == s for c in checks) for s in ("pass", "warn", "fail")}
    st.html(
        charts.card_css(pal)
        + '<div class="sp-row"><span class="sp-muted">Overall status</span>'
        + charts.status_badge(q["status"], pal, kind="quality")
        + f'<span class="sp-muted">Data as of {q["as_of"]}</span></div>'
    )
    cols = st.columns(4)
    cols[0].metric("Checks passed", f"{counts['pass']}")
    cols[1].metric("Within tolerance", f"{counts['warn']}")
    cols[2].metric("Failed", f"{counts['fail']}")
    cols[3].metric("Sources", f"{len(q['sources'])}")
    problems = [c for c in checks if c["status"] != "pass"]
    if problems:
        st.subheader("Checks that did not fully pass")
        st.html(charts.check_list(problems, pal))
    _plain(_quality_sentence(q, counts))

    st.subheader("Sources")
    src = pd.DataFrame(q["sources"])
    _table_now(
        pd.DataFrame(
            {
                "Source": src["source"],
                "Description": src["description"],
                "Rows loaded": src["rows_loaded"].map(lambda v: f"{v:,}"),
                "Filled cells": src["completeness"].map(lambda v: f"{v * 100:.1f}%"),
                "Status": src["status"].map(lambda s: charts.QUALITY_STATUS[s][2]),
            }
        )
    )

    st.subheader("Completeness")
    comp = [c for c in q["completeness"] if c["filled_share"] < 1]
    full = len(q["completeness"]) - len(comp)
    if comp:
        rows = [(f"{c['source']}.{c['column']}", c["filled_share"]) for c in comp]
        st.html(charts.meters(sorted(rows, key=lambda r: r[1]), pal))
    st.caption(
        f"{full} other columns are filled in on every row. A gap is not always a fault: some "
        "columns are optional by design, such as a comment box, so the checks above are what "
        "says whether a gap matters."
    )

    st.subheader("Freshness")
    fresh = pd.DataFrame(q["freshness"])
    if len(fresh):
        _table_now(
            pd.DataFrame(
                {
                    "Source": fresh["source"],
                    "Latest record": fresh["latest"],
                    "Age (days)": fresh["age_days"],
                    "Allowed (days)": fresh["max_age_days"],
                    "Status": fresh["status"].map(lambda s: charts.QUALITY_STATUS[s][2]),
                }
            )
        )
    all_checks = pd.DataFrame(checks)
    all_checks["status"] = all_checks["status"].map(lambda s: charts.QUALITY_STATUS[s][2])
    _table(all_checks, f"All {len(checks)} checks")


def _table_now(df: pd.DataFrame) -> None:
    st.dataframe(df, hide_index=True, width="stretch")


def _quality_sentence(q: dict, counts: dict) -> str:
    label = charts.QUALITY_STATUS[q["status"]][2].lower()
    text = (
        f"Of {sum(counts.values())} checks, {counts['pass']} passed, {counts['warn']} found "
        f"problems within their tolerance and {counts['fail']} failed, so the data's status "
        f"is {label}."
    )
    if counts["fail"]:
        text += " Results built on the failing columns should not be published until fixed."
    elif counts["warn"]:
        text += " The problems are small enough to report on, and are listed so they get fixed."
    stale = [f["source"] for f in q["freshness"] if f["status"] != "pass"]
    if stale:
        text += f" Out of date: {', '.join(stale)}."
    return text


def dictionary() -> None:
    out, pal = _ctx()
    st.title("KPI dictionary")
    st.caption(
        "Every KPI is defined once, in the KPI file. The same definition computes the numbers, "
        "builds this dashboard and writes the documentation, so they cannot disagree."
    )
    st.subheader("Logic model")
    cols = st.columns(len(STAGES))
    for col, (stage, (title, help_text)) in zip(cols, STAGES.items(), strict=True):
        with col, st.container(border=True):
            st.markdown(f"**{title}**")
            st.caption(help_text)
            names = [k.name for k in out.kpis.kpis if k.logic_model == stage]
            st.markdown("\n".join(f"- {_md(n)}" for n in names) if names else "None defined")
    st.subheader("Definitions")
    rows = []
    for k in out.kpis.kpis:
        target = fmt_value(k, k.target) if k.target is not None else ""
        rows.append(
            {
                "KPI": k.name,
                "Group": k.group,
                "In plain language": k.plain_language,
                "Definition": k.definition,
                "Formula": k.formula,
                "Better when": {
                    "higher_is_better": "higher",
                    "lower_is_better": "lower",
                    "neutral": "neither",
                }[k.direction],
                "Target": target + (f" ({k.target_note})" if target and k.target_note else ""),
                "Reported": k.reporting or k.frequency,
                "Owner": k.owner,
                "Source": k.data_source,
            }
        )
    table = pd.DataFrame(rows)
    st.dataframe(table, hide_index=True, width="stretch")
    st.download_button(
        "Download the dictionary (CSV)",
        table.to_csv(index=False).encode("utf-8"),
        file_name="kpi_dictionary.csv",
        mime="text/csv",
        icon=":material/download:",
    )


# --------------------------------------------------------------------------
# Shell
# --------------------------------------------------------------------------


def _sidebar(out: data.Outputs) -> None:
    with st.sidebar:
        st.markdown(f"**{_md(out.cfg.project)}**")
        if out.quality:
            st.caption(f"Data as of {out.quality['as_of']}")
        if out.last_run:
            when = out.last_run["finished_utc"].replace("T", " ")[:16]
            st.caption(f"Results from perf {out.last_run['command']} at {when} UTC")
        st.caption(f"Config: {out.path.name}")


def main(path: Path | None = None) -> None:
    global _PATH
    st.set_page_config(
        page_title="Service performance", page_icon=":material/monitoring:", layout="wide"
    )
    _PATH = Path(path) if path is not None else config_path()
    try:
        out, _ = _ctx()
    except (FileNotFoundError, ValueError) as exc:
        st.error(f"Could not load the results: {exc}")
        st.stop()
    if not out.summary:
        st.error(
            f"No results in {out.cfg.output_dir}. Run perf run --config {_PATH} first, "
            "then reload this page."
        )
        st.stop()
    _sidebar(out)
    pages = [
        st.Page(overview, title="Overview", icon=":material/dashboard:", default=True),
        st.Page(trends, title="Trends", icon=":material/show_chart:", url_path="trends"),
        st.Page(drill_down, title="Drill-down", icon=":material/bar_chart:", url_path="drill-down"),
        st.Page(
            release_impact, title="Release impact", icon=":material/science:", url_path="impact"
        ),
        st.Page(feedback, title="Feedback themes", icon=":material/forum:", url_path="feedback"),
        st.Page(
            data_quality, title="Data quality", icon=":material/fact_check:", url_path="quality"
        ),
        st.Page(dictionary, title="KPI dictionary", icon=":material/menu_book:", url_path="kpis"),
    ]
    st.navigation(pages).run()


if __name__ == "__main__":
    main()
