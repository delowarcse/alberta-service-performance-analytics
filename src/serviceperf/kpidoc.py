"""Write the KPI dictionary and the data model as Markdown.

Both pages are generated from the project config and the KPI file, the same
YAML that computes the numbers and builds the dashboard, so the documentation
cannot fall out of step with what the code does. Edit the YAML, then run
`perf docs` again.
"""

from __future__ import annotations

from pathlib import Path

from serviceperf.config import KPI, KPIDictionary, ProjectConfig
from serviceperf.metrics import fmt_value

STAGES = {
    "input": ("Inputs", "What the service spends: staff, money, systems."),
    "activity": ("Activities", "What the service does with them."),
    "output": ("Outputs", "What it delivers: requests handled, calls answered, sessions."),
    "outcome": ("Outcomes", "What changes for the people served: speed, success, satisfaction."),
}
BETTER = {"higher_is_better": "higher", "lower_is_better": "lower", "neutral": "neither"}
FREQUENCY = {
    "day": "daily",
    "week": "weekly",
    "month": "monthly",
    "quarter": "quarterly",
    "year": "yearly",
    "fiscal_quarter": "by fiscal quarter",
    "fiscal_year": "by fiscal year",
}
MONTHS = [
    *("January", "February", "March", "April", "May", "June"),
    *("July", "August", "September", "October", "November", "December"),
]


def tolerance_text(kpi: KPI) -> str:
    """The band that counts as near target, in the KPI's own units."""
    if kpi.unit == "percent":
        return f"{kpi.target_tolerance * 100:.1f} points"
    return fmt_value(kpi, kpi.target_tolerance)


def target_text(kpi: KPI) -> str:
    if kpi.target is None:
        return "none"
    text = fmt_value(kpi, kpi.target)
    if kpi.target_tolerance and kpi.direction != "neutral":
        text += f" (near target within {tolerance_text(kpi)})"
    elif kpi.target_tolerance:
        text += f" (met within {tolerance_text(kpi)} either side)"
    return text


def computed_as(kpi: KPI) -> str:
    """The aggregate SQL, with the fact it runs over and any filter."""
    where = f", where `{kpi.where}`" if kpi.where else ""
    if not kpi.is_ratio:
        return f"`{kpi.expression}` over `{kpi.fact}`{where}"
    parts = []
    for label, agg in (("numerator", kpi.numerator), ("denominator", kpi.denominator)):
        extra = f", where `{agg.where}`" if agg.where else ""
        parts.append(f"{label} `{agg.expression}` over `{agg.fact or kpi.fact}`{extra}")
    return "; ".join(parts) + (f" (both{where})" if where else "")


def table_rows(kpis: KPIDictionary) -> list[dict]:
    """One row per KPI, for the dashboard's definitions table and its CSV download."""
    rows = []
    for k in kpis.kpis:
        target = fmt_value(k, k.target) if k.target is not None else ""
        rows.append(
            {
                "KPI": k.name,
                "Group": k.group,
                "In plain language": k.plain_language,
                "Definition": k.definition,
                "Formula": k.formula,
                "Better when": BETTER[k.direction],
                "Target": target + (f" ({k.target_note})" if target and k.target_note else ""),
                "Reported": k.reporting or FREQUENCY[k.frequency],
                "Owner": k.owner,
                "Source": k.data_source,
            }
        )
    return rows


def _cell(text: str) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def _table(header: list[str], rows: list[list[str]]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(_cell(c) for c in row) + " |" for row in rows]
    return lines


def _generated(cfg_label: str) -> list[str]:
    return [
        f"<!-- Written by `perf docs --config {cfg_label}`. Edit the YAML, not this page. -->",
        "",
    ]


def kpi_markdown(cfg: ProjectConfig, kpis: KPIDictionary, cfg_label: str) -> str:
    lines = ["# KPI dictionary", "", *_generated(cfg_label)]
    lines += [
        f"Every KPI below is defined once, in `{cfg.kpi_file.name}`. The same definitions "
        "compute the numbers, build the dashboard and write this page. To change one, edit "
        f"the file and run `perf docs --config {cfg_label}` again.",
        "",
        "## Logic model",
        "",
        "A logic model reads from what a service spends to what changes for the people "
        "it serves. Each KPI sits at one stage.",
        "",
    ]
    stage_rows = []
    for stage, (title, help_text) in STAGES.items():
        names = [k.name for k in kpis.kpis if k.logic_model == stage]
        stage_rows.append([title, help_text, "; ".join(names) if names else "none defined"])
    lines += _table(["Stage", "What it covers", "KPIs"], stage_rows)
    lines += ["", "## At a glance", ""]
    lines += _table(
        ["KPI", "Group", "Stage", "Better when", "Target", "Reported"],
        [
            [
                k.name,
                k.group,
                k.logic_model,
                BETTER[k.direction],
                fmt_value(k, k.target) if k.target is not None else "",
                FREQUENCY[k.frequency],
            ]
            for k in kpis.kpis
        ],
    )
    fiscal = MONTHS[cfg.fiscal_year_start_month - 1]
    groups = list(dict.fromkeys(k.group for k in kpis.kpis))
    for group in groups:
        lines += ["", f"## {group}"]
        for k in (k for k in kpis.kpis if k.group == group):
            period = FREQUENCY[k.frequency]
            if k.frequency.startswith("fiscal"):
                period += f" (the fiscal year starts in {fiscal})"
            items = [
                ("ID", f"`{k.id}`"),
                ("Definition", k.definition),
                ("Formula", k.formula),
                ("Computed as", computed_as(k)),
                ("Unit", k.unit),
                ("Better when", BETTER[k.direction]),
                ("Target", target_text(k)),
                ("Target note", k.target_note),
                ("Logic model stage", k.logic_model),
                ("Period", period),
                (
                    "Provisional",
                    f"until {k.maturity_days} days after a period ends" if k.maturity_days else "",
                ),
                ("Breakdowns", ", ".join(k.dimensions)),
                ("Data source", k.data_source),
                ("Owner", k.owner),
                ("Reporting", k.reporting),
            ]
            lines += ["", f"### {k.name}", "", f"*{k.plain_language}*", ""]
            lines += [f"- **{label}:** {value}" for label, value in items if value]
    return "\n".join(lines) + "\n"


def model_markdown(cfg: ProjectConfig, cfg_label: str) -> str:
    lines = ["# Data model", "", *_generated(cfg_label)]
    lines += [
        "`perf ingest` loads each source into DuckDB and builds a star schema from the "
        "`facts` section of the config: one fact table per fact, one dimension table per "
        "dimension, and a shared date dimension. The same tables are exported as CSV and "
        "Parquet for Power BI (see [Power BI](powerbi.md)).",
        "",
        "## Tables",
        "",
    ]
    dims = sorted({d for f in cfg.facts for d in f.dimensions})
    rows = [[f"fact_{f.name}", f.grain or "source row", f"`{f.source}`"] for f in cfg.facts]
    rows += [["dim_date", "day", "every date the facts cover"]]
    for d in dims:
        used = [f"`fact_{f.name}`" for f in cfg.facts if d in f.dimensions]
        rows.append([f"dim_{d}", d.replace("_", " "), "values in " + ", ".join(used)])
    lines += _table(["Table", "One row per", "Built from"], rows)
    lines += [
        "",
        "Every fact table has a `date_key` (the date as YYYYMMDD) that joins to "
        "`dim_date`, and one `<dimension>_key` per dimension that joins to "
        "`dim_<dimension>`. A dimension used by more than one fact is shared by them "
        "(a conformed dimension), so one slicer filters both. A missing value becomes "
        "the member `(not recorded)`, so no fact row drops out of a join. `dim_date` "
        "carries year, quarter, month, ISO week, day of week, weekend flag, and the "
        "fiscal year and quarter (the fiscal year starts in "
        f"{MONTHS[cfg.fiscal_year_start_month - 1]}).",
    ]
    for f in cfg.facts:
        lines += ["", f"## fact_{f.name}", ""]
        if f.description:
            lines += [f"{f.description}. Built from source `{f.source}`, dated by `{f.date}`.", ""]
        if f.dimensions:
            lines += ["**Dimensions**", ""]
            lines += _table(
                ["Dimension", "Source column"],
                [[d, f"`{col}`"] for d, col in f.dimensions.items()],
            )
            lines += [""]
        lines += ["**Measures**", ""]
        lines += _table(
            ["Measure", "SQL over each source row"],
            [[m, f"`{' '.join(expr.split())}`"] for m, expr in f.measures.items()],
        )
    return "\n".join(lines) + "\n"


def write(cfg: ProjectConfig, kpis: KPIDictionary, out_dir: Path, cfg_label: str) -> list[Path]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    pages = {
        "kpis.md": kpi_markdown(cfg, kpis, cfg_label),
        "data-model.md": model_markdown(cfg, cfg_label),
    }
    paths = []
    for name, text in pages.items():
        path = out_dir / name
        path.write_text(text, encoding="utf-8", newline="\n")
        paths.append(path)
    return paths
