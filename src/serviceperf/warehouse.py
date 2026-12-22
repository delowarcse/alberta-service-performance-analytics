"""Load sources into DuckDB and model them as a star schema.

Tables in the warehouse:

- `src_<source>`: each source as loaded, with renames, types and filters applied;
- `dim_date`: one row per day across every fact, with calendar and fiscal
  attributes (Alberta's fiscal year starts on April 1 by default);
- `dim_<dimension>`: one row per value of each dimension, shared by every
  fact that uses the same dimension name (a conformed dimension), with a
  "(not recorded)" member for missing values;
- `fact_<fact>`: surrogate keys and measures, one row per source row;
- `v_<fact>`: the fact joined back to its dimensions. KPI expressions run
  against these views, so they may only use a fact's date attributes,
  dimensions and measures: the semantic layer is exactly what the config
  declares, no more.

The dimension and fact tables are what `export` writes for Power BI.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict, dataclass, field
from pathlib import Path

import duckdb
import pandas as pd

from serviceperf.config import ConfigError, FactConfig, ProjectConfig, SourceConfig

# Single-row queries read with fetchall()[0]: DuckDB 2 keeps a fetchone()
# result open, and an open result blocks the next statement on the connection.
NOT_RECORDED = "(not recorded)"
DUCKDB_SUFFIXES = (".duckdb", ".db")
SQLITE_SUFFIXES = (".sqlite", ".sqlite3")
DUCKDB_TYPES = {
    "str": "VARCHAR",
    "int": "BIGINT",
    "float": "DOUBLE",
    "bool": "BOOLEAN",
    "date": "DATE",
    "datetime": "TIMESTAMP",
}
DATE_COLUMNS = (
    "date_key",
    "date",
    "year",
    "quarter",
    "month",
    "month_name",
    "iso_week",
    "day_of_week",
    "day_name",
    "is_weekend",
    "fiscal_year",
    "fiscal_year_start",
    "fiscal_quarter",
)


@dataclass
class LoadResult:
    source: str
    rows_read: int
    rows_loaded: int
    columns: list[str]
    # Values that were present but could not be read as the configured type.
    type_failures: dict[str, int] = field(default_factory=dict)


def q(name: str) -> str:
    """Quote an identifier for DuckDB."""
    return '"' + name.replace('"', '""') + '"'


def _lit(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def connect(path: Path | None = None, read_only: bool = False) -> duckdb.DuckDBPyConnection:
    if path is None:
        return duckdb.connect()
    path = Path(path)
    if read_only and not path.exists():
        raise ConfigError(f"No warehouse at {path}: run `perf ingest` first")
    path.parent.mkdir(parents=True, exist_ok=True)
    return duckdb.connect(str(path), read_only=read_only)


def columns_of(con, table: str) -> dict[str, str]:
    """Column names and DuckDB types of a table or view, in order."""
    rows = con.execute(f"SELECT column_name, column_type FROM (DESCRIBE {table})").fetchall()
    return {name: typ for name, typ in rows}


# --------------------------------------------------------------------------
# Sources
# --------------------------------------------------------------------------


def _read(con: duckdb.DuckDBPyConnection, src: SourceConfig) -> duckdb.DuckDBPyRelation:
    path = Path(src.path)
    suffix = path.suffix.lower()
    if suffix == ".parquet":
        return con.sql(f"SELECT * FROM read_parquet({_lit(str(path))})")
    if suffix in (".csv", ".txt", ".tsv"):
        # Every column is read as text and the configured types are applied
        # afterwards, so one bad value becomes a counted failure, not a crash
        # halfway through a large file.
        delim = "\\t" if suffix == ".tsv" else ","
        return con.sql(
            f"SELECT * FROM read_csv({_lit(str(path))}, header = true, all_varchar = true, "
            f"delim = '{delim}')"
        )
    if suffix in (".xlsx", ".xls"):
        df = pd.read_excel(path, sheet_name=src.sheet or 0, dtype=str)
        return con.from_df(df)
    if suffix in DUCKDB_SUFFIXES + SQLITE_SUFFIXES:
        if not src.table:
            raise ConfigError(
                f"Source '{src.name}' is a database file: set 'table' to the table to read"
            )
        if suffix in SQLITE_SUFFIXES:
            # Python's own sqlite3 keeps this offline: DuckDB would download
            # its SQLite extension on first use.
            lite = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
            try:
                df = pd.read_sql_query(f"SELECT * FROM {src.table}", lite)
            except Exception as exc:
                raise ConfigError(
                    f"Source '{src.name}': cannot read table '{src.table}': {exc}"
                ) from exc
            finally:
                lite.close()
            return con.from_df(df)
        alias = f"db_{src.name}"
        con.execute(f"ATTACH IF NOT EXISTS {_lit(str(path))} AS {alias} (READ_ONLY)")
        try:
            return con.sql(f"SELECT * FROM {alias}.{src.table}")
        except duckdb.Error as exc:
            raise ConfigError(
                f"Source '{src.name}': cannot read table '{src.table}': {exc}"
            ) from exc
    raise ConfigError(
        f"Source '{src.name}': unsupported file type '{suffix}'. Use .csv, .tsv, .parquet, "
        ".xlsx, or a .duckdb or .sqlite database with 'table'."
    )


def load_source(con: duckdb.DuckDBPyConnection, src: SourceConfig) -> LoadResult:
    rel = _read(con, src)
    raw = f"raw_{src.name}"
    con.execute(f"DROP TABLE IF EXISTS {raw}")
    rel.create(raw)
    raw_types = columns_of(con, raw)
    missing = [c for c in src.rename if c not in raw_types]
    if missing:
        raise ConfigError(
            f"Source '{src.name}': columns to rename not found: {missing}. "
            f"Available: {list(raw_types)}"
        )
    names = {c: src.rename.get(c, c) for c in raw_types}
    final_cols = list(names.values())
    configured = list(src.types) + list(src.checks) + list(src.date_formats)
    for col in configured:
        if col not in final_cols:
            raise ConfigError(
                f"Source '{src.name}': column '{col}' is configured but not in the data. "
                f"Available (after renames): {final_cols}"
            )

    selects, failures = [], {}
    for old, new in names.items():
        expr = q(old)
        if new in src.types:
            kind = src.types[new]
            target = DUCKDB_TYPES[kind]
            fmt = src.date_formats.get(new)
            if fmt and kind in ("date", "datetime"):
                cast = f"CAST(try_strptime(CAST({expr} AS VARCHAR), {_lit(fmt)}) AS {target})"
            else:
                cast = f"TRY_CAST({expr} AS {target})"
            n_bad = con.execute(
                f"SELECT count(*) FROM {raw} WHERE {expr} IS NOT NULL "
                f"AND trim(CAST({expr} AS VARCHAR)) <> '' AND {cast} IS NULL"
            ).fetchall()[0][0]
            if n_bad:
                failures[new] = int(n_bad)
            expr = cast
        elif raw_types[old].upper().startswith("VARCHAR"):
            expr = f"NULLIF(trim({expr}), '')"
        selects.append(f"{expr} AS {q(new)}")

    where = f"WHERE {src.filter}" if src.filter else ""
    table = f"src_{src.name}"
    try:
        con.execute(
            f"CREATE OR REPLACE TABLE {table} AS SELECT {', '.join(selects)} FROM {raw} {where}"
        )
    except duckdb.Error as exc:
        raise ConfigError(f"Source '{src.name}': could not apply the filter: {exc}") from exc
    rows_read = con.execute(f"SELECT count(*) FROM {raw}").fetchall()[0][0]
    rows_loaded = con.execute(f"SELECT count(*) FROM {table}").fetchall()[0][0]
    con.execute(f"DROP TABLE {raw}")
    return LoadResult(src.name, int(rows_read), int(rows_loaded), final_cols, failures)


# --------------------------------------------------------------------------
# Star schema
# --------------------------------------------------------------------------


def _fiscal_label(start_month: int) -> str:
    # "2025-26" for a fiscal year starting in April 2025; "2025" when it is the calendar year.
    if start_month == 1:
        return "CAST(fy AS VARCHAR)"
    return "CAST(fy AS VARCHAR) || '-' || lpad(CAST((fy + 1) % 100 AS VARCHAR), 2, '0')"


def build_dim_date(con, start: pd.Timestamp, end: pd.Timestamp, fiscal_start_month: int) -> None:
    s = int(fiscal_start_month)
    con.execute(
        f"""
        CREATE OR REPLACE TABLE dim_date AS
        WITH days AS (
            SELECT CAST(d AS DATE) AS d
            FROM range(DATE '{start.date()}', DATE '{end.date()}' + INTERVAL 1 DAY,
                       INTERVAL 1 DAY) t(d)
        ), f AS (
            SELECT d, CASE WHEN month(d) >= {s} THEN year(d) ELSE year(d) - 1 END AS fy
            FROM days
        )
        SELECT CAST(strftime(d, '%Y%m%d') AS INTEGER) AS date_key,
               d AS date,
               year(d) AS year,
               quarter(d) AS quarter,
               month(d) AS month,
               strftime(d, '%B') AS month_name,
               weekofyear(d) AS iso_week,
               isodow(d) AS day_of_week,
               strftime(d, '%A') AS day_name,
               isodow(d) >= 6 AS is_weekend,
               {_fiscal_label(s)} AS fiscal_year,
               fy AS fiscal_year_start,
               'Q' || CAST(((month(d) - {s} + 12) % 12) // 3 + 1 AS VARCHAR) AS fiscal_quarter
        FROM f ORDER BY d
        """
    )


def _check_fact(con, fact: FactConfig) -> None:
    clash = [n for n in list(fact.dimensions) + list(fact.measures) if n in DATE_COLUMNS]
    if clash:
        raise ConfigError(
            f"Fact '{fact.name}': names {clash} clash with date attributes; rename them "
            f"(reserved: {', '.join(DATE_COLUMNS)})"
        )
    both = set(fact.dimensions) & set(fact.measures)
    if both:
        raise ConfigError(f"Fact '{fact.name}': {sorted(both)} is both a dimension and a measure")
    cols = columns_of(con, f"src_{fact.source}")
    if fact.date not in cols:
        raise ConfigError(
            f"Fact '{fact.name}': date column '{fact.date}' is not in source '{fact.source}' "
            f"(columns: {list(cols)})"
        )
    if not cols[fact.date].upper().startswith(("DATE", "TIMESTAMP")):
        raise ConfigError(
            f"Fact '{fact.name}': date column '{fact.date}' is {cols[fact.date]}, not a date. "
            f"Declare it under the source's types, e.g. types: {{{fact.date}: date}}"
        )
    for dim, col in fact.dimensions.items():
        if col not in cols:
            raise ConfigError(
                f"Fact '{fact.name}': dimension '{dim}' uses column '{col}', which is not in "
                f"source '{fact.source}' (columns: {list(cols)})"
            )


def build_star(con, cfg: ProjectConfig) -> dict[str, int]:
    """Build dim_date, the dimensions, the facts and the KPI views."""
    lo = hi = None
    for f in cfg.facts:
        _check_fact(con, f)
        a, b = con.execute(
            f"SELECT min(CAST({q(f.date)} AS DATE)), max(CAST({q(f.date)} AS DATE)) "
            f"FROM src_{f.source}"
        ).fetchall()[0]
        if a is None:
            raise ConfigError(f"Fact '{f.name}': date column '{f.date}' has no dates")
        lo = a if lo is None else min(lo, a)
        hi = b if hi is None else max(hi, b)
    build_dim_date(con, pd.Timestamp(lo), pd.Timestamp(hi), cfg.fiscal_year_start_month)

    # Conformed dimensions: one table per dimension name, across facts.
    by_dim: dict[str, list[str]] = {}
    for f in cfg.facts:
        for dim, col in f.dimensions.items():
            by_dim.setdefault(dim, []).append(
                f"SELECT DISTINCT COALESCE(CAST({q(col)} AS VARCHAR), '{NOT_RECORDED}') AS v "
                f"FROM src_{f.source}"
            )
    for dim, parts in by_dim.items():
        con.execute(
            f"CREATE OR REPLACE TABLE dim_{dim} AS SELECT "
            f"CAST(row_number() OVER (ORDER BY v) AS INTEGER) AS {dim}_key, v AS {q(dim)} "
            f"FROM ({' UNION '.join(parts)}) ORDER BY v"
        )

    counts = {}
    for f in cfg.facts:
        base_cols = [f"CAST({q(f.date)} AS DATE) AS __date"]
        base_cols += [f"{q(col)} AS __dim_{dim}" for dim, col in f.dimensions.items()]
        base_cols += [f"({expr}) AS {q(m)}" for m, expr in f.measures.items()]
        joins = [
            f"LEFT JOIN dim_{dim} ON dim_{dim}.{q(dim)} = "
            f"COALESCE(CAST(base.__dim_{dim} AS VARCHAR), '{NOT_RECORDED}')"
            for dim in f.dimensions
        ]
        sql = (
            f"CREATE OR REPLACE TABLE fact_{f.name} AS "
            f"WITH base AS (SELECT {', '.join(base_cols)} FROM src_{f.source} "
            f"WHERE {q(f.date)} IS NOT NULL) "
            "SELECT CAST(strftime(__date, '%Y%m%d') AS INTEGER) AS date_key"
            + "".join(f", dim_{d}.{d}_key" for d in f.dimensions)
            + "".join(f", base.{q(m)}" for m in f.measures)
            + " FROM base "
            + " ".join(joins)
        )
        try:
            con.execute(sql)
        except duckdb.Error as exc:
            raise ConfigError(
                f"Fact '{f.name}': a measure could not be computed: {exc}\n"
                "Measures are SQL over the source's columns. CSV columns are text unless "
                "listed under the source's 'types'."
            ) from exc
        con.execute(
            f"CREATE OR REPLACE VIEW v_{f.name} AS SELECT dd.*"
            + "".join(f", dim_{d}.{q(d)}" for d in f.dimensions)
            + "".join(f", fct.{q(m)}" for m in f.measures)
            + f" FROM fact_{f.name} fct JOIN dim_date dd ON fct.date_key = dd.date_key "
            + " ".join(f"LEFT JOIN dim_{d} ON fct.{d}_key = dim_{d}.{d}_key" for d in f.dimensions)
        )
        counts[f.name] = int(con.execute(f"SELECT count(*) FROM fact_{f.name}").fetchall()[0][0])
    return counts


def star_tables(cfg: ProjectConfig) -> list[str]:
    dims = sorted({d for f in cfg.facts for d in f.dimensions})
    return ["dim_date", *[f"dim_{d}" for d in dims], *[f"fact_{f.name}" for f in cfg.facts]]


def schema_description(con, cfg: ProjectConfig) -> dict:
    """Tables, columns and relationships of the star schema, for BI tools and docs."""
    tables = {}
    for t in star_tables(cfg):
        tables[t] = {
            "rows": int(con.execute(f"SELECT count(*) FROM {t}").fetchall()[0][0]),
            "columns": columns_of(con, t),
        }
    rels = []
    for f in cfg.facts:
        rels.append({"from": f"fact_{f.name}.date_key", "to": "dim_date.date_key"})
        for d in f.dimensions:
            rels.append({"from": f"fact_{f.name}.{d}_key", "to": f"dim_{d}.{d}_key"})
    facts = {
        f.name: {
            "description": f.description,
            "grain": f.grain,
            "period": f.period,
            "measures": f.measures,
        }
        for f in cfg.facts
    }
    return {"tables": tables, "relationships": rels, "facts": facts}


def export(con, cfg: ProjectConfig, out_dir: Path) -> list[Path]:
    """Write the star schema for Power BI or any other BI tool."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for table in star_tables(cfg):
        rel = con.table(table)
        for fmt in cfg.export.formats:
            path = out_dir / f"{table}.{fmt}"
            if fmt == "parquet":
                rel.write_parquet(str(path))
            else:
                rel.write_csv(str(path), header=True)
            written.append(path)
    schema = out_dir / "schema.json"
    schema.write_text(json.dumps(schema_description(con, cfg), indent=2), encoding="utf-8")
    written.append(schema)
    return written


def ingest(cfg: ProjectConfig, db_path: Path, log=print) -> dict:
    """Load every source, build the star schema and export it. Returns a summary."""
    db_path = Path(db_path)
    for stale in (db_path, db_path.with_name(db_path.name + ".wal")):
        if stale.exists():
            stale.unlink()
    con = connect(db_path)
    try:
        loads = []
        for src in cfg.sources:
            res = load_source(con, src)
            loads.append(res)
            bad = sum(res.type_failures.values())
            note = f", {bad:,} unreadable values" if bad else ""
            log(f"  loaded {src.name}: {res.rows_loaded:,} of {res.rows_read:,} rows{note}")
        counts = build_star(con, cfg)
        for name, n in counts.items():
            log(f"  fact_{name}: {n:,} rows")
        files = export(con, cfg, cfg.output_dir / "export")
        log(f"  exported {len(files)} files to {cfg.output_dir / 'export'}")
        summary = {"sources": [asdict(r) for r in loads], "facts": counts}
        con.execute("CREATE OR REPLACE TABLE meta_load (summary VARCHAR)")
        con.execute("INSERT INTO meta_load VALUES (?)", [json.dumps(summary)])
        return summary
    finally:
        con.close()


def load_summary(con) -> dict:
    row = con.execute("SELECT summary FROM meta_load").fetchall()[0]
    return json.loads(row[0])


def fact_range(con, fact: str) -> tuple[pd.Timestamp, pd.Timestamp]:
    a, b = con.execute(f"SELECT min(date), max(date) FROM v_{fact}").fetchall()[0]
    return pd.Timestamp(a), pd.Timestamp(b)
