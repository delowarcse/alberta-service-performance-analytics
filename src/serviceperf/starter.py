"""perf init: a starting project for your own data.

Without a data file, the commented templates are copied. With one, its
columns are read with DuckDB's CSV sniffer (or from the types a Parquet or
Excel file already carries) and the config is filled in:

- column names that are awkward in SQL are renamed to snake_case;
- every date, number and true/false column gets its type, and dates written
  other than year first get their format;
- the first date column dates the fact, a column with a distinct value on
  every row becomes the id, text columns with a few distinct values become
  dimensions, and number columns become measures;
- a monthly volume KPI gives `perf run` something to compute at once.

The result is a starting point to edit, not a finished set of KPIs.
"""

from __future__ import annotations

import os
import re
from importlib import resources
from pathlib import Path

import pandas as pd
import yaml

from serviceperf.config import ConfigError, load_config
from serviceperf.warehouse import DATE_COLUMNS

TEMPLATES = ("project.yaml", "kpis.yaml")

_TYPES = {
    "DATE": "date",
    "BOOLEAN": "bool",
    "FLOAT": "float",
    "DOUBLE": "float",
}
_INTS = {"TINYINT", "SMALLINT", "INTEGER", "BIGINT", "HUGEINT"}
_DATE_WORDS = ("date", "received", "created", "submitted", "opened", "start")
MAX_DIMENSION_VALUES = 50
MAX_LISTED_VALUES = 12


def _config_type(duck: str) -> str:
    duck = duck.upper()
    if duck.startswith("TIMESTAMP"):
        return "datetime"
    if duck.startswith("DECIMAL"):
        return "float"
    if duck.lstrip("U") in _INTS:
        return "int"
    return _TYPES.get(duck, "str")


def snake(name: str) -> str:
    s = re.sub(r"[^0-9A-Za-z]+", "_", name).strip("_").lower() or "column"
    return f"c_{s}" if s[0].isdigit() else s


def _lit(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _qi(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def profile(path: Path) -> tuple[pd.DataFrame, dict[str, str | None]]:
    """One row per column: name, type, distinct values, filled rows; and the date formats."""
    import duckdb

    con = duckdb.connect()
    suffix = path.suffix.lower()
    formats: dict[str, str | None] = {"date": None, "datetime": None}
    if suffix in (".csv", ".tsv", ".txt"):
        sniffed = con.execute(
            "SELECT DateFormat, TimestampFormat FROM sniff_csv(?)", [str(path)]
        ).fetchall()[0]
        formats = {"date": sniffed[0], "datetime": sniffed[1]}
        con.execute(f"CREATE VIEW t AS SELECT * FROM read_csv({_lit(str(path))})")
    elif suffix == ".parquet":
        con.execute(f"CREATE VIEW t AS SELECT * FROM read_parquet({_lit(str(path))})")
    elif suffix in (".xlsx", ".xls"):
        con.register("t", pd.read_excel(path))
    else:
        raise ConfigError(f"perf init reads CSV, TSV, Parquet or Excel files, not '{suffix}'")
    cols = [(r[0], r[1]) for r in con.execute("DESCRIBE t").fetchall()]
    if not cols:
        raise ConfigError(f"{path} has no columns")
    counts = ", ".join(f"count(DISTINCT {_qi(c)}), count({_qi(c)})" for c, _ in cols)
    row = con.execute(f"SELECT count(*), {counts} FROM t").fetchall()[0]
    rows, rest = row[0], row[1:]
    out = pd.DataFrame(
        {
            "column": [c for c, _ in cols],
            "duckdb_type": [t for _, t in cols],
            "type": [_config_type(t) for _, t in cols],
            "distinct": rest[0::2],
            "filled": rest[1::2],
        }
    )
    out["rows"] = rows
    out["name"] = _unique([snake(c) for c in out["column"]])
    values = {}
    for c, n in zip(out["column"], out["distinct"], strict=True):
        if 0 < n <= MAX_LISTED_VALUES:
            values[c] = [
                v[0]
                for v in con.execute(
                    f"SELECT DISTINCT {_qi(c)} FROM t WHERE {_qi(c)} IS NOT NULL ORDER BY 1"
                ).fetchall()
            ]
    out["values"] = out["column"].map(values)
    con.close()
    return out, formats


def _unique(names: list[str]) -> list[str]:
    seen: dict[str, int] = {}
    out = []
    for n in names:
        seen[n] = seen.get(n, 0) + 1
        out.append(n if seen[n] == 1 else f"{n}_{seen[n]}")
    return out


def _pick_date(prof: pd.DataFrame) -> str:
    dates = prof[prof["type"].isin(["date", "datetime"])]
    if dates.empty:
        raise ConfigError(
            "perf init found no date column, and a fact needs one. If dates are written in "
            "an unusual way, run perf init without --data and set date_formats by hand"
        )
    named = dates[dates["name"].str.contains("|".join(_DATE_WORDS))]
    return (named if not named.empty else dates)["name"].iloc[0]


def build(path: Path, out_dir: Path) -> tuple[dict, dict]:
    """The project and KPI config for one data file, as dictionaries."""
    prof, formats = profile(path)
    name = snake(path.stem)
    date_col = _pick_date(prof)
    rows = int(prof["rows"].iloc[0])
    ids = prof[(prof["distinct"] == rows) & (prof["type"].isin(["str", "int"])) & (rows > 1)]
    id_col = ids["name"].iloc[0] if not ids.empty else None
    is_dim = (
        (prof["type"] == "str")
        & prof["distinct"].between(2, MAX_DIMENSION_VALUES)
        & (prof["distinct"] <= 0.5 * prof["filled"])
    )
    dims = prof[is_dim]
    numbers = prof[prof["type"].isin(["int", "float", "bool"]) & (prof["name"] != id_col)]

    source: dict = {"name": name, "path": Path(os.path.relpath(path, out_dir)).as_posix()}
    source["description"] = f"{path.name}, {rows:,} rows when perf init read it"
    rename = {c: n for c, n in zip(prof["column"], prof["name"], strict=True) if c != n}
    if rename:
        source["rename"] = rename
    source["types"] = {n: t for n, t in zip(prof["name"], prof["type"], strict=True) if t != "str"}
    iso = {"date": "%Y-%m-%d", "datetime": "%Y-%m-%d %H:%M:%S"}
    date_formats = {
        n: formats[t]
        for n, t in zip(prof["name"], prof["type"], strict=True)
        if t in iso and formats.get(t) and formats[t] != iso[t]
    }
    if date_formats:
        source["date_formats"] = date_formats
    checks: dict = {date_col: {"nullable": False, "not_in_future": True}}
    if id_col:
        checks[id_col] = {"nullable": False, "unique": True}
    for _, d in dims.iterrows():
        if isinstance(d["values"], list):
            checks[d["name"]] = {"isin": [str(v) for v in d["values"]]}
    source["checks"] = checks

    # Dimension and measure names share the fact's views with the date
    # attributes (year, month and the rest), so a clashing name gets a suffix.
    taken = set(DATE_COLUMNS) | {"records"}
    dimensions = {}
    for n in dims["name"]:
        key = n if n not in taken else f"{n}_field"
        dimensions[key] = n
        taken.add(key)
    measures = {"records": "1"}
    for _, m in numbers.iterrows():
        key = m["name"] if m["name"] not in taken else f"{m['name']}_field"
        col = _qi(m["name"])
        measures[key] = f"CAST({col} AS INTEGER)" if m["type"] == "bool" else col
        taken.add(key)
    fact = {
        "name": name,
        "source": name,
        "grain": "one row of the file",
        "date": date_col,
        "dimensions": dimensions,
        "measures": measures,
    }
    project = {
        "project": path.stem.replace("_", " ").strip().capitalize() or "My service",
        "description": f"Performance of the service recorded in {path.name}.",
        "output_dir": "outputs",
        "kpi_file": "kpis.yaml",
        "fiscal_year_start_month": 4,
        "sources": [source],
        "facts": [fact],
    }
    kpis = {
        "kpis": [
            {
                "id": "volume",
                "name": "Volume",
                "group": project["project"],
                "fact": name,
                "expression": "count(*)",
                "unit": "count",
                "direction": "neutral",
                "frequency": "month",
                "dimensions": list(dimensions)[:3],
                "logic_model": "output",
                "definition": f"Rows in {path.name}, by the month of {date_col}.",
                "formula": "count of rows",
                "plain_language": f"How many records {path.name} holds for each month.",
                "data_source": path.name,
                "owner": "Service owner",
            }
        ]
    }
    return project, kpis


_HEADER = """\
# Written by perf init from {data}. Check every setting: the types, checks
# and dimensions are guesses from the data as it was when perf init read it.
# docs/configuration.md describes every setting, and perf init --out
# another-folder (without --data) writes a fuller example to learn from.
# Then run: perf run --config {config}

"""

_KPI_HEADER = """\
# One KPI to start from. Add your own below: ratios such as completion
# rates, medians such as days to complete, targets and logic model stages.
# The template written by perf init without --data has an example of each.

"""


def init(out_dir: Path, data: Path | None = None, force: bool = False) -> list[Path]:
    out_dir = Path(out_dir)
    targets = [out_dir / n for n in TEMPLATES]
    existing = [str(p) for p in targets if p.exists()]
    if existing and not force:
        raise ConfigError(f"{', '.join(existing)} already exists; pass --force to overwrite")
    out_dir.mkdir(parents=True, exist_ok=True)
    if data is None:
        folder = resources.files("serviceperf") / "templates"
        for name, target in zip(TEMPLATES, targets, strict=True):
            target.write_text((folder / name).read_text(encoding="utf-8"), encoding="utf-8")
        load_config(targets[0], check_files=False)
        return targets
    data = Path(data)
    if not data.exists():
        raise ConfigError(f"data file not found: {data}")
    project, kpis = build(data.resolve(), out_dir.resolve())
    header = _HEADER.format(data=data.name, config=targets[0].as_posix())
    targets[0].write_text(header + yaml.safe_dump(project, sort_keys=False), encoding="utf-8")
    targets[1].write_text(_KPI_HEADER + yaml.safe_dump(kpis, sort_keys=False), encoding="utf-8")
    load_config(targets[0])
    return targets
