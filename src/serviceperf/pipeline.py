"""The analysis steps in order, shared by the command line and the dashboard.

Each step reads the warehouse that `ingest` builds and writes its results
to the project's output folder, where the dashboard and Power BI pick them
up. Every run is recorded in run_log.jsonl in that folder.
"""

from __future__ import annotations

import datetime as dt
import json
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

from serviceperf import __version__, feedback, impact, metrics, quality, warehouse
from serviceperf.config import KPIDictionary, ProjectConfig

STEPS = ("ingest", "validate", "kpis", "impact", "feedback")


def warehouse_path(cfg: ProjectConfig) -> Path:
    return cfg.output_dir / "warehouse.duckdb"


@contextmanager
def _reading(cfg: ProjectConfig):
    con = warehouse.connect(warehouse_path(cfg), read_only=True)
    try:
        yield con
    finally:
        # Windows keeps the file locked while a connection is open, and the
        # next ingest has to replace it.
        con.close()


def ingest(cfg: ProjectConfig, log=print) -> dict:
    return warehouse.ingest(cfg, warehouse_path(cfg), log=log)


def validate(cfg: ProjectConfig, log=print) -> dict:
    with _reading(cfg) as con:
        report = quality.run_checks(con, cfg)
    quality.write_report(report, cfg.output_dir)
    counts = Counter(c["status"] for c in report["checks"])
    log(
        f"  {report['status']}: {counts['pass']} checks passed, {counts['warn']} within "
        f"tolerance, {counts['fail']} failed"
    )
    for c in report["checks"]:
        if c["status"] != "pass":
            log(
                f"  {c['status']:4s}  {c['source']}: {c['description']} - {c['failures']:,} "
                f"of {c['rows']:,} rows ({c['failure_rate']:.1%}, tolerance {c['tolerance']:.1%})"
            )
    for f in report["freshness"]:
        if f["status"] != "pass":
            log(
                f"  {f['status']:4s}  {f['source']}: latest {f['date_column']} is {f['latest']}, "
                f"{f['age_days']} days before {f['as_of']} (limit {f['max_age_days']})"
            )
    return report


def blocks(report: dict, strict: bool = False) -> bool:
    """Whether the quality report should stop the run."""
    return report["status"] == "fail" or (strict and report["status"] == "warn")


def kpis(cfg: ProjectConfig, kpi_dict: KPIDictionary, log=print) -> list[metrics.KPIResult]:
    with _reading(cfg) as con:
        results = metrics.compute_all(con, cfg, kpi_dict, log=log)
    metrics.write_results(results, cfg.output_dir)
    return results


def impacts(cfg: ProjectConfig, kpi_dict: KPIDictionary, log=print, simulate=True) -> list[dict]:
    stale = cfg.output_dir / "impact.json"
    if not cfg.impact:
        stale.unlink(missing_ok=True)
        log("  no impact section in the config")
        return []
    results = []
    with _reading(cfg) as con:
        for imp in cfg.impact:
            if not simulate:
                imp = imp.model_copy(update={"simulation": None})
            elif imp.simulation:
                log(f"  {imp.name}: re-running the methods on {imp.simulation.runs} fresh draws")
            results.append(impact.run(con, cfg, kpi_dict, imp))
            log(f"  {imp.name}: {results[-1]['narrative']}")
    impact.write_results(results, cfg.output_dir)
    return results


def themes(cfg: ProjectConfig, log=print, client=None) -> feedback.FeedbackResult | None:
    if not cfg.feedback:
        (cfg.output_dir / "feedback.json").unlink(missing_ok=True)
        log("  no feedback section in the config")
        return None
    with _reading(cfg) as con:
        res = feedback.run(
            con, cfg.feedback, seed=cfg.seed, cache_dir=cfg.output_dir, log=log, client=client
        )
    feedback.write_results(res, cfg.output_dir)
    log(f"  {res.summary['narrative']}")
    return res


def record(cfg: ProjectConfig, command: str, seconds: float, status: str, **details) -> Path:
    """Append one line to the run log."""
    path = cfg.output_dir / "run_log.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    entry = {
        "finished_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "command": command,
        "project": cfg.project,
        "version": __version__,
        "seconds": round(seconds, 1),
        "status": status,
        **details,
    }
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, default=str) + "\n")
    return path


def outputs_ready(cfg: ProjectConfig) -> bool:
    """Whether a full run has left results for the dashboard to show."""
    needed = ["warehouse.duckdb", "quality.json", "kpi_summary.json"]
    needed += ["impact.json"] if cfg.impact else []
    needed += ["feedback.json"] if cfg.feedback else []
    return all((cfg.output_dir / name).exists() for name in needed)
