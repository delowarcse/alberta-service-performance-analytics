"""Data quality: completeness, validity and freshness of every source.

Validity rules come from each source's `checks` in the config and run as a
pandera schema, so the rules are written once, read like a data contract and
produce a count of failing rows for each rule. A rule passes when no row fails,
warns when the failures stay within the rule's tolerance, and fails otherwise.
Values that could not be read as their configured type (counted at load time)
are reported as validity failures too.
"""

from __future__ import annotations

import datetime as dt
import json
import warnings
from dataclasses import asdict, dataclass
from pathlib import Path

import duckdb
import pandas as pd

from serviceperf.config import ColumnCheck, ConfigError, ProjectConfig, SourceConfig
from serviceperf.warehouse import columns_of, load_summary, q

with warnings.catch_warnings():
    warnings.simplefilter("ignore")
    import pandera.pandas as pa

STATUS_RANK = {"pass": 0, "warn": 1, "fail": 2}


@dataclass
class CheckResult:
    source: str
    column: str
    rule: str
    description: str
    rows: int
    failures: int
    tolerance: float

    @property
    def failure_rate(self) -> float:
        return self.failures / self.rows if self.rows else 0.0

    @property
    def status(self) -> str:
        if self.failures == 0:
            return "pass"
        return "warn" if self.failure_rate <= self.tolerance else "fail"

    def to_dict(self) -> dict:
        d = asdict(self)
        d["failure_rate"] = self.failure_rate
        d["status"] = self.status
        return d


def _short_list(values: list) -> str:
    shown = ", ".join(str(v) for v in values[:6])
    return shown + (f" and {len(values) - 6} more" if len(values) > 6 else "")


def _bound(value, series: pd.Series, col: str, rule: str):
    """Make a config bound comparable with the column's values."""
    if pd.api.types.is_datetime64_any_dtype(series):
        if not isinstance(value, dt.date):
            raise ConfigError(f"Check '{rule}' on date column '{col}' needs a date, got {value!r}")
        return pd.Timestamp(value)
    if isinstance(value, dt.date):
        raise ConfigError(f"Check '{rule}' on column '{col}' compares a date with non-date values")
    return value


def _column_rules(col: str, chk: ColumnCheck, series: pd.Series, as_of: dt.date):
    """The pandera checks for one column, with a plain-language description of each."""
    rules = []
    if chk.isin is not None:
        rules.append(
            ("allowed values", f"{col} is one of: {_short_list(chk.isin)}", pa.Check.isin(chk.isin))
        )
    if chk.min is not None:
        rules.append(
            (
                "minimum",
                f"{col} is at least {chk.min}",
                pa.Check.ge(_bound(chk.min, series, col, "min")),
            )
        )
    if chk.max is not None:
        rules.append(
            (
                "maximum",
                f"{col} is at most {chk.max}",
                pa.Check.le(_bound(chk.max, series, col, "max")),
            )
        )
    if chk.regex is not None:
        rules.append(
            ("pattern", f"{col} matches the pattern {chk.regex}", pa.Check.str_matches(chk.regex))
        )
    if chk.not_in_future:
        if not pd.api.types.is_datetime64_any_dtype(series):
            raise ConfigError(f"Check 'not_in_future' needs a date column; '{col}' is not one")
        # Anything up to the end of the as-of day is allowed.
        limit = pd.Timestamp(as_of) + pd.Timedelta(days=1)
        rules.append(
            ("not in future", f"{col} is not after the as-of date {as_of}", pa.Check.lt(limit))
        )
    return rules


def _validate_source(con, src: SourceConfig, as_of: dt.date, rows: int) -> list[CheckResult]:
    if not src.checks:
        return []
    available = columns_of(con, f"src_{src.name}")
    needed = list(src.checks)
    for col, chk in src.checks.items():
        if chk.not_before and chk.not_before not in available:
            raise ConfigError(
                f"Source '{src.name}': check on '{col}' refers to column '{chk.not_before}', "
                "which is not in the data"
            )
        if chk.not_before and chk.not_before not in needed:
            needed.append(chk.not_before)
    df = con.execute(f"SELECT {', '.join(q(c) for c in needed)} FROM src_{src.name}").df()

    columns, labels, frame_checks, results = {}, {}, [], []
    for col, chk in src.checks.items():
        rules = _column_rules(col, chk, df[col], as_of)
        labels[col] = rules
        columns[col] = pa.Column(
            checks=[r[2] for r in rules], nullable=chk.nullable, unique=chk.unique, coerce=False
        )
        if chk.not_before:
            other = chk.not_before
            frame_checks.append(
                pa.Check(
                    lambda d, c=col, o=other: d[c].isna() | d[o].isna() | (d[c] >= d[o]),
                    name=f"{col}|{other}",
                )
            )
    schema = pa.DataFrameSchema(columns, checks=frame_checks, strict=False)
    failed: dict[tuple[str, str], set] = {}
    try:
        schema.validate(df, lazy=True)
    except pa.errors.SchemaErrors as exc:
        fc = exc.failure_cases
        for rec in fc.itertuples(index=False):
            if rec.schema_context == "DataFrameSchema":
                col, other = str(rec.check).split("|")
                key = (col, f"not before {other}")
            elif rec.check == "not_nullable":
                key = (rec.column, "not null")
            elif rec.check == "field_uniqueness":
                key = (rec.column, "unique")
            else:
                key = (rec.column, labels[rec.column][int(rec.check_number)][0])
            failed.setdefault(key, set()).add(rec.index)

    for col, chk in src.checks.items():
        spec = []
        if not chk.nullable:
            spec.append(("not null", f"{col} is always filled in"))
        if chk.unique:
            spec.append(("unique", f"{col} has no repeated values"))
        spec += [(label, desc) for label, desc, _ in labels[col]]
        if chk.not_before:
            spec.append((f"not before {chk.not_before}", f"{col} is not before {chk.not_before}"))
        for label, desc in spec:
            n = len(failed.get((col, label), ()))
            results.append(CheckResult(src.name, col, label, desc, rows, n, chk.tolerance))
    return results


def _row_rules(con, src: SourceConfig, rows: int) -> list[CheckResult]:
    results = []
    for rule in src.rules:
        try:
            n = con.execute(
                f"SELECT count(*) FROM (SELECT ({rule.sql}) AS ok FROM src_{src.name}) "
                "WHERE NOT COALESCE(ok, TRUE)"
            ).fetchall()[0][0]
        except duckdb.Error as exc:
            raise ConfigError(
                f"Source '{src.name}': rule '{rule.name}' failed to run: {exc}"
            ) from exc
        desc = rule.description or rule.sql
        results.append(
            CheckResult(src.name, "(row rule)", rule.name, desc, rows, int(n), rule.tolerance)
        )
    return results


def _completeness(con, src: SourceConfig) -> list[dict]:
    cols = list(columns_of(con, f"src_{src.name}"))
    exprs = ", ".join(f"count({q(c)})" for c in cols)
    row = con.execute(f"SELECT count(*), {exprs} FROM src_{src.name}").fetchall()[0]
    n = row[0]
    return [
        {
            "source": src.name,
            "column": c,
            "rows": n,
            "filled": int(v),
            "filled_share": (v / n) if n else 0.0,
        }
        for c, v in zip(cols, row[1:], strict=True)
    ]


def _freshness(con, src: SourceConfig, as_of: dt.date) -> dict | None:
    if src.freshness is None:
        return None
    col = src.freshness.date_column
    latest = con.execute(f"SELECT max(CAST({q(col)} AS DATE)) FROM src_{src.name}").fetchall()[0][0]
    if latest is None:
        return {
            "source": src.name,
            "date_column": col,
            "latest": None,
            "age_days": None,
            "max_age_days": src.freshness.max_age_days,
            "status": "fail",
        }
    age = (as_of - latest).days
    return {
        "source": src.name,
        "date_column": col,
        "latest": str(latest),
        "as_of": str(as_of),
        "age_days": age,
        "max_age_days": src.freshness.max_age_days,
        "status": "pass" if age <= src.freshness.max_age_days else "fail",
    }


def run_checks(con, cfg: ProjectConfig) -> dict:
    """Run every check against the loaded warehouse and return the report."""
    as_of = cfg.as_of or dt.date.today()
    loads = {s["source"]: s for s in load_summary(con)["sources"]}
    report = {"as_of": str(as_of), "sources": [], "checks": [], "completeness": [], "freshness": []}
    for src in cfg.sources:
        load = loads[src.name]
        rows = load["rows_loaded"]
        checks = _validate_source(con, src, as_of, rows) + _row_rules(con, src, rows)
        for col, n_bad in load["type_failures"].items():
            checks.append(
                CheckResult(
                    src.name,
                    col,
                    "type",
                    f"{col} values can be read as {src.types[col]}",
                    load["rows_read"],
                    n_bad,
                    0.0,
                )
            )
        completeness = _completeness(con, src)
        fresh = _freshness(con, src, as_of)
        statuses = [c.status for c in checks] + ([fresh["status"]] if fresh else [])
        overall = max(statuses, key=STATUS_RANK.get) if statuses else "pass"
        report["sources"].append(
            {
                "source": src.name,
                "description": src.description,
                "rows_read": load["rows_read"],
                "rows_loaded": rows,
                "rows_filtered_out": load["rows_read"] - rows,
                "columns": len(completeness),
                "completeness": (sum(c["filled_share"] for c in completeness) / len(completeness))
                if completeness
                else 1.0,
                "rules": len(checks),
                "rules_passed": sum(c.status == "pass" for c in checks),
                "rules_warned": sum(c.status == "warn" for c in checks),
                "rules_failed": sum(c.status == "fail" for c in checks),
                "freshness": fresh["status"] if fresh else "not checked",
                "status": overall,
            }
        )
        report["checks"] += [c.to_dict() for c in checks]
        report["completeness"] += completeness
        if fresh:
            report["freshness"].append(fresh)
    worst = [s["status"] for s in report["sources"]]
    report["status"] = max(worst, key=STATUS_RANK.get) if worst else "pass"
    return report


def write_report(report: dict, out_dir: Path) -> list[Path]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = [out_dir / "quality.json"]
    paths[0].write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    for key in ("sources", "checks", "completeness", "freshness"):
        path = out_dir / f"quality_{key}.csv"
        pd.DataFrame(report[key]).to_csv(path, index=False)
        paths.append(path)
    return paths


def load_report(out_dir: Path) -> dict | None:
    path = Path(out_dir) / "quality.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
