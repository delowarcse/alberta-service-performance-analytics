"""Project configuration and the KPI dictionary.

Two YAML files drive everything:

- the project config names the source tables, the checks they must pass, the
  star schema built from them (facts with a date, dimensions and measures),
  and any release impact or feedback analysis;
- the KPI dictionary (`kpis.yaml`) defines every KPI once. The same
  definitions compute the numbers, build the dashboard and write the KPI
  reference in the docs, so the three can never disagree.

Validation errors name the file, the entry and what to change.
"""

from __future__ import annotations

import datetime as dt
import re
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

NAME_PATTERN = r"^[a-z][a-z0-9_]*$"
Frequency = Literal["day", "week", "month", "quarter", "year", "fiscal_quarter", "fiscal_year"]
Unit = Literal[
    "count", "percent", "ratio", "days", "hours", "minutes", "seconds", "currency", "score"
]
Direction = Literal["higher_is_better", "lower_is_better", "neutral"]
LogicModelStage = Literal["input", "activity", "output", "outcome"]
ColumnType = Literal["str", "int", "float", "bool", "date", "datetime"]
FREQUENCY_RANK = {
    "day": 0,
    "week": 1,
    "month": 2,
    "quarter": 3,
    "fiscal_quarter": 3,
    "year": 4,
    "fiscal_year": 4,
}


class ConfigError(ValueError):
    """A configuration problem described in terms the user can act on."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --------------------------------------------------------------------------
# Sources and checks
# --------------------------------------------------------------------------


class ColumnCheck(_Strict):
    nullable: bool = True
    unique: bool = False
    isin: list[Any] | None = None
    min: float | dt.date | None = None
    max: float | dt.date | None = None
    regex: str | None = None
    # Another date column this one may not precede, e.g. closed after requested.
    not_before: str | None = None
    not_in_future: bool = False
    # Share of rows allowed to fail before the check counts as failed. Real
    # administrative data is rarely perfect, so a small tolerance turns a known,
    # accepted defect into a warning instead of a failure.
    tolerance: float = Field(default=0.0, ge=0, le=1)


class RowRule(_Strict):
    """A condition every row should meet, written in SQL over the source's columns.

    A row where the condition cannot be evaluated (a missing value) is not
    counted as failing: completeness is reported separately.
    """

    name: str
    sql: str
    description: str = ""
    tolerance: float = Field(default=0.0, ge=0, le=1)


class Freshness(_Strict):
    date_column: str
    # Older than this (counted from the run's as-of date) and the source is stale.
    max_age_days: int = Field(ge=0)


class SourceConfig(_Strict):
    name: str = Field(pattern=NAME_PATTERN)
    path: Path
    description: str = ""
    table: str | None = Field(default=None, pattern=r"^[A-Za-z_][A-Za-z0-9_.]*$")
    sheet: str | None = None
    rename: dict[str, str] = Field(default_factory=dict)
    types: dict[str, ColumnType] = Field(default_factory=dict)
    # strptime formats for dates stored as text in another layout, e.g. "%d/%m/%Y".
    date_formats: dict[str, str] = Field(default_factory=dict)
    checks: dict[str, ColumnCheck] = Field(default_factory=dict)
    rules: list[RowRule] = Field(default_factory=list)
    freshness: Freshness | None = None
    # An optional SQL condition applied when the source is loaded.
    filter: str | None = None


# --------------------------------------------------------------------------
# Star schema
# --------------------------------------------------------------------------


class FactConfig(_Strict):
    name: str = Field(pattern=NAME_PATTERN)
    source: str
    description: str = ""
    grain: str = ""
    date: str
    # The length of time one row covers. Daily records leave this as "day";
    # a table of quarterly totals dated by quarter start sets "quarter", so the
    # last quarter counts as complete and no KPI asks for a finer frequency.
    period: Frequency = "day"
    dimensions: dict[str, str] = Field(default_factory=dict)
    measures: dict[str, str] = Field(default_factory=dict)

    @field_validator("dimensions", "measures")
    @classmethod
    def _names(cls, v: dict[str, str]) -> dict[str, str]:
        bad = [k for k in v if not re.match(NAME_PATTERN, k)]
        if bad:
            raise ValueError(f"names must be lower case letters, digits and underscores: {bad}")
        return v


# --------------------------------------------------------------------------
# KPI dictionary
# --------------------------------------------------------------------------


class Aggregate(_Strict):
    """An aggregate SQL expression evaluated over one fact."""

    expression: str
    fact: str | None = None  # defaults to the KPI's fact
    where: str | None = None


class KPI(_Strict):
    id: str = Field(pattern=NAME_PATTERN)
    name: str
    group: str
    fact: str
    # Either one aggregate expression, or a numerator and a denominator.
    expression: str | None = None
    numerator: Aggregate | None = None
    denominator: Aggregate | None = None
    where: str | None = None
    unit: Unit
    direction: Direction = "neutral"
    frequency: Frequency = "month"
    target: float | None = None
    # Within this distance of the target counts as "near target".
    target_tolerance: float = 0.0
    target_note: str = ""
    dimensions: list[str] = Field(default_factory=list)
    # Periods younger than this many days are provisional: for example, the
    # share of requests closed within 30 days cannot be known for last week.
    maturity_days: int = Field(default=0, ge=0)
    decimals: int | None = None
    logic_model: LogicModelStage = "output"
    definition: str
    formula: str
    plain_language: str
    data_source: str
    owner: str
    reporting: str = ""

    @model_validator(mode="after")
    def _one_form(self) -> KPI:
        ratio = self.numerator is not None or self.denominator is not None
        if ratio and (self.numerator is None or self.denominator is None):
            raise ValueError("a ratio KPI needs both numerator and denominator")
        if ratio == (self.expression is not None):
            raise ValueError("give either 'expression' or 'numerator' and 'denominator', not both")
        return self

    @property
    def is_ratio(self) -> bool:
        return self.numerator is not None

    def facts_used(self) -> set[str]:
        if not self.is_ratio:
            return {self.fact}
        return {self.numerator.fact or self.fact, self.denominator.fact or self.fact}


class KPIDictionary(_Strict):
    kpis: list[KPI]

    @model_validator(mode="after")
    def _unique(self) -> KPIDictionary:
        ids = [k.id for k in self.kpis]
        dup = sorted({i for i in ids if ids.count(i) > 1})
        if dup:
            raise ValueError(f"KPI ids must be unique; repeated: {dup}")
        return self

    def get(self, kpi_id: str) -> KPI:
        for k in self.kpis:
            if k.id == kpi_id:
                return k
        raise KeyError(kpi_id)


# --------------------------------------------------------------------------
# Analyses
# --------------------------------------------------------------------------


class Experiment(_Strict):
    arm_column: str
    control: str
    treatment: str
    start: dt.date
    end: dt.date
    # The planned share of trials in the treatment arm, for the sample ratio check.
    treatment_share: float = Field(default=0.5, gt=0, lt=1)


class Simulation(_Strict):
    """Re-run the methods on fresh synthetic draws to check them against the truth."""

    # The truth.json that perf synth writes next to the data it generates.
    truth_file: Path
    runs: int = Field(default=200, ge=10)
    seed: int = 1000


class ImpactConfig(_Strict):
    name: str
    kpi: str
    release_date: dt.date
    description: str = ""
    # Days left out of the time series model, such as an experiment that
    # exposed only part of the traffic to the change.
    exclude_start: dt.date | None = None
    exclude_end: dt.date | None = None
    # The time series model sums days into weeks and uses 91 days either side
    # of the release; impact.its explains why (simulated coverage).
    frequency: Literal["day", "week"] = "week"
    its_window_days: int | None = Field(default=91, ge=42)
    # Weekday terms in the daily model; weekly bins already balance the week.
    day_of_week_effects: bool = True
    before_after_days: int = Field(default=56, ge=7)
    experiment: Experiment | None = None
    alpha: float = Field(default=0.05, gt=0, lt=0.5)
    power: float = Field(default=0.8, gt=0, lt=1)
    minimum_detectable_effect: float | None = None
    # Only for synthetic data, where the true effect is known.
    true_effect: float | None = None
    simulation: Simulation | None = None


class FeedbackConfig(_Strict):
    source: str
    text_column: str
    date_column: str
    # Compare theme shares across this column, such as the version of a form.
    group_column: str | None = None
    # Identifies each comment; needed only to check the themes against a truth file.
    id_column: str | None = None
    # How many themes to cut the tree into, or auto: where the tree has its
    # largest gap between min_themes and max_themes. See feedback.py.
    n_themes: int | Literal["auto"] = "auto"
    min_themes: int = Field(default=3, ge=2)
    max_themes: int = Field(default=10, ge=2)
    # Clustering compares every pair of distinct comments, so it uses at most
    # this many; the rest join the theme they are closest to.
    max_distinct: int = Field(default=3000, ge=100, le=20000)
    examples: int = Field(default=5, ge=1, le=20)
    # Opt-in: send each theme's masked example comments and top terms to
    # Claude to name and describe it. Off by default; see feedback.py.
    summarizer: Literal["none", "anthropic"] = "none"
    model: str = "claude-opus-5-5"
    # A file with the true theme of each comment, for synthetic data only.
    truth: Path | None = None
    truth_id_column: str | None = None  # defaults to id_column

    @model_validator(mode="after")
    def _ranges(self) -> FeedbackConfig:
        if self.min_themes > self.max_themes:
            raise ValueError("feedback.min_themes is larger than feedback.max_themes")
        if isinstance(self.n_themes, int) and self.n_themes < 2:
            raise ValueError("feedback.n_themes must be at least 2, or auto")
        if self.truth and not self.id_column:
            raise ValueError("feedback.truth needs id_column to match comments to the truth")
        return self


class ExportConfig(_Strict):
    formats: list[Literal["parquet", "csv"]] = Field(default_factory=lambda: ["parquet", "csv"])


class ProjectConfig(_Strict):
    project: str
    description: str = ""
    output_dir: Path
    kpi_file: Path
    as_of: dt.date | None = None
    fiscal_year_start_month: int = Field(default=4, ge=1, le=12)
    sources: list[SourceConfig]
    facts: list[FactConfig]
    impact: list[ImpactConfig] = Field(default_factory=list)
    feedback: FeedbackConfig | None = None
    export: ExportConfig = Field(default_factory=ExportConfig)
    seed: int = 42

    @model_validator(mode="after")
    def _references(self) -> ProjectConfig:
        names = [s.name for s in self.sources]
        if len(set(names)) != len(names):
            raise ValueError("source names must be unique")
        fact_names = [f.name for f in self.facts]
        if len(set(fact_names)) != len(fact_names):
            raise ValueError("fact names must be unique")
        for f in self.facts:
            if f.source not in names:
                raise ValueError(f"fact '{f.name}' uses source '{f.source}', which is not defined")
        if self.feedback and self.feedback.source not in names:
            raise ValueError(f"feedback.source '{self.feedback.source}' is not a defined source")
        return self

    def source(self, name: str) -> SourceConfig:
        return next(s for s in self.sources if s.name == name)

    def fact(self, name: str) -> FactConfig:
        return next(f for f in self.facts if f.name == name)


# --------------------------------------------------------------------------
# Loading
# --------------------------------------------------------------------------


def _format_error(exc: ValidationError, label: str, raw: dict) -> str:
    lines = [f"{label} has {exc.error_count()} problem(s):"]
    for err in exc.errors():
        loc = list(err["loc"])
        where = []
        node: Any = raw
        for part in loc:
            # Name list entries by their name or id rather than their position.
            if isinstance(part, int) and isinstance(node, list) and part < len(node):
                item = node[part]
                ident = item.get("id") or item.get("name") if isinstance(item, dict) else None
                where.append(f"[{ident}]" if ident else f"[{part}]")
                node = item
            else:
                where.append(f".{part}" if where else str(part))
                node = node.get(part) if isinstance(node, dict) else None
        msg = err["msg"].removeprefix("Value error, ")
        if err["type"] == "extra_forbidden":
            msg = "unknown setting (check the spelling)"
        elif err["type"] == "missing":
            msg = "required setting is missing"
        lines.append(f"  - {''.join(where) or '(top level)'}: {msg}")
    return "\n".join(lines)


def _read_yaml(path: Path) -> dict:
    if not path.exists():
        raise ConfigError(f"File not found: {path}")
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigError(f"{path} is not valid YAML: {exc}") from exc
    if not isinstance(raw, dict):
        raise ConfigError(f"{path} should contain settings (key: value pairs), not a list or text")
    return raw


def _resolve(base: Path, p: Path | None) -> Path | None:
    if p is None:
        return None
    return p if p.is_absolute() else (base / p).resolve()


def load_kpis(path: Path) -> KPIDictionary:
    path = Path(path)
    raw = _read_yaml(path)
    try:
        return KPIDictionary.model_validate(raw)
    except ValidationError as exc:
        raise ConfigError(_format_error(exc, f"KPI file {path}", raw)) from exc


def config_from_dict(raw: dict, base_dir: Path, label: str = "config") -> ProjectConfig:
    try:
        cfg = ProjectConfig.model_validate(raw)
    except ValidationError as exc:
        raise ConfigError(_format_error(exc, label, raw)) from exc
    cfg.output_dir = _resolve(base_dir, cfg.output_dir)
    cfg.kpi_file = _resolve(base_dir, cfg.kpi_file)
    for s in cfg.sources:
        s.path = _resolve(base_dir, s.path)
    if cfg.feedback and cfg.feedback.truth:
        cfg.feedback.truth = _resolve(base_dir, cfg.feedback.truth)
    for imp in cfg.impact:
        if imp.simulation:
            imp.simulation.truth_file = _resolve(base_dir, imp.simulation.truth_file)
    return cfg


def load_config(path: Path, check_files: bool = True) -> tuple[ProjectConfig, KPIDictionary]:
    """Load a project config and its KPI dictionary, and check they agree."""
    path = Path(path)
    cfg = config_from_dict(_read_yaml(path), path.parent, label=f"Config {path}")
    kpis = load_kpis(cfg.kpi_file)
    check_consistency(cfg, kpis)
    if check_files:
        for s in cfg.sources:
            if not s.path.exists():
                raise ConfigError(
                    f"Source '{s.name}': file not found: {s.path}\n"
                    "Check the path (relative paths start from the config file's folder), "
                    "or run `perf download` / `perf synth` first if it is demo data."
                )
    return cfg, kpis


def check_consistency(cfg: ProjectConfig, kpis: KPIDictionary) -> None:
    facts = {f.name: f for f in cfg.facts}
    problems = []
    for k in kpis.kpis:
        for fname in k.facts_used():
            if fname not in facts:
                problems.append(
                    f"KPI '{k.id}' uses fact '{fname}', which the config does not define"
                )
        for fname in sorted(k.facts_used() & set(facts)):
            missing = [d for d in k.dimensions if d not in facts[fname].dimensions]
            if missing:
                problems.append(
                    f"KPI '{k.id}' lists dimensions {missing} that fact '{fname}' does not have "
                    f"(it has {sorted(facts[fname].dimensions)})"
                )
            if FREQUENCY_RANK[k.frequency] < FREQUENCY_RANK[facts[fname].period]:
                problems.append(
                    f"KPI '{k.id}' is reported by {k.frequency}, but fact '{fname}' holds one row "
                    f"per {facts[fname].period}; use a frequency of {facts[fname].period} or longer"
                )
    for imp in cfg.impact:
        try:
            k = kpis.get(imp.kpi)
        except KeyError:
            problems.append(
                f"impact '{imp.name}' uses KPI '{imp.kpi}', which is not in the KPI file"
            )
            continue
        if not k.is_ratio:
            problems.append(
                f"impact '{imp.name}' needs a ratio KPI (numerator and denominator) so it can "
                f"count successes and trials; '{k.id}' is a single expression"
            )
        elif imp.experiment and k.unit != "percent":
            problems.append(
                f"impact '{imp.name}' has an A/B test, which compares two proportions, so its "
                f"KPI must be a share of trials (unit 'percent'); '{k.id}' is in '{k.unit}'"
            )
    if problems:
        raise ConfigError("Config and KPI file disagree:\n  - " + "\n  - ".join(problems))
