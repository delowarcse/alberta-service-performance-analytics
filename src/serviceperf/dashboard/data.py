"""Reading a finished run's outputs for the dashboard.

The dashboard never recomputes anything: it reads what `perf run` wrote,
so the numbers on screen are the numbers in the output folder, in Power BI
and in the README.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from serviceperf.config import KPI, KPIDictionary, ProjectConfig, load_config


@dataclass
class Outputs:
    path: Path
    cfg: ProjectConfig
    kpis: KPIDictionary
    summary: list[dict]
    values: pd.DataFrame
    dimensions: pd.DataFrame
    quality: dict | None
    impacts: list[dict]
    impact_series: list[pd.DataFrame]
    feedback: dict | None
    feedback_monthly: pd.DataFrame | None
    last_run: dict | None

    def kpi(self, kpi_id: str) -> KPI:
        return self.kpis.get(kpi_id)

    def summary_of(self, kpi_id: str) -> dict:
        return next(s for s in self.summary if s["id"] == kpi_id)

    def series(self, kpi_id: str) -> pd.DataFrame:
        s = self.values[self.values["kpi_id"] == kpi_id]
        return s.sort_values("period_start").reset_index(drop=True)

    def groups(self) -> dict[str, list[dict]]:
        """KPI summaries by group, in the order of the KPI file."""
        out: dict[str, list[dict]] = {}
        for s in self.summary:
            out.setdefault(s["group"], []).append(s)
        return out

    def drill_downs(self) -> dict[str, list[str]]:
        """The dimensions each KPI was broken down by in the run."""
        d = self.dimensions
        if d.empty:
            return {}
        pairs = d[["kpi_id", "dimension"]].drop_duplicates()
        out: dict[str, list[str]] = {}
        for kpi_id, dim in pairs.itertuples(index=False):
            out.setdefault(kpi_id, []).append(dim)
        return out


def stamp(path: Path) -> float:
    """When the outputs last changed, so a cache can tell a new run from an old one."""
    cfg, _ = load_config(path, check_files=False)
    files = [cfg.output_dir / n for n in ("run_log.jsonl", "kpi_summary.json")]
    return max((f.stat().st_mtime for f in files if f.exists()), default=0.0)


def _json(path: Path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def _table(path: Path) -> pd.DataFrame:
    return pd.read_parquet(path) if path.exists() else pd.DataFrame()


def load(path: Path) -> Outputs:
    path = Path(path)
    cfg, kpis = load_config(path, check_files=False)
    out = cfg.output_dir
    impacts = _json(out / "impact.json") or []
    series = [
        pd.read_csv(out / r["methods"]["interrupted time series"]["series"], parse_dates=["date"])
        for r in impacts
    ]
    monthly = _table(out / "feedback_by_month.parquet")
    log = out / "run_log.jsonl"
    last = None
    if log.exists():
        lines = [x for x in log.read_text(encoding="utf-8").splitlines() if x.strip()]
        last = json.loads(lines[-1]) if lines else None
    return Outputs(
        path=path,
        cfg=cfg,
        kpis=kpis,
        summary=_json(out / "kpi_summary.json") or [],
        values=_table(out / "kpi_values.parquet"),
        dimensions=_table(out / "kpi_dimensions.parquet"),
        quality=_json(out / "quality.json"),
        impacts=impacts,
        impact_series=series,
        feedback=_json(out / "feedback.json"),
        feedback_monthly=None if monthly.empty else monthly,
        last_run=last,
    )
