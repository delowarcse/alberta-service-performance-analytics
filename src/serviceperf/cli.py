"""Command line interface.

perf demo       run everything on the bundled sample and open the dashboard
perf init       start a project for your own data
perf run        ingest, validate, kpis, impact and feedback, in order
perf ingest     load the sources and build the DuckDB star schema
perf validate   run the data quality checks
perf kpis       compute every KPI in the KPI file
perf impact     analyse the releases in the config
perf feedback   find themes in free-text feedback
perf dashboard  open the Streamlit dashboard
perf docs       write the KPI dictionary and data model as Markdown
perf download   fetch the public demo datasets in full
perf synth      generate the synthetic ePermit service data

Exit codes: 0 when the command worked, 1 when the data failed a quality
check (or, with --strict, came within tolerance of failing), 2 for an error
in the config, the data files or the command.
"""

from __future__ import annotations

import argparse
import importlib.util
import shutil
import subprocess
import sys
import time
from importlib import resources
from pathlib import Path

from serviceperf import __version__

DEMO_CONFIG = Path("configs/demo.yaml")


def _config_path(args) -> Path:
    if args.config:
        return Path(args.config)
    for candidate in (Path("project.yaml"), DEMO_CONFIG):
        if candidate.exists():
            return candidate
    from serviceperf.config import ConfigError

    raise ConfigError(
        "No config found: pass --config, run perf init to create project.yaml, or run perf demo"
    )


def _load(args, check_files: bool = True):
    from serviceperf.config import load_config

    path = _config_path(args)
    cfg, kpis = load_config(path, check_files=check_files)
    return path, cfg, kpis


def _timed(cfg, command: str, fn, **details):
    from serviceperf import pipeline

    start = time.perf_counter()
    result = fn()
    pipeline.record(cfg, command, time.perf_counter() - start, "ok", **details)
    return result


# --------------------------------------------------------------------------
# One step at a time
# --------------------------------------------------------------------------


def _cmd_ingest(args) -> int:
    from serviceperf import pipeline

    _, cfg, _ = _load(args)
    summary = _timed(cfg, "ingest", lambda: pipeline.ingest(cfg))
    print(f"Warehouse: {pipeline.warehouse_path(cfg)} ({sum(summary['facts'].values()):,} rows)")
    return 0


def _cmd_validate(args) -> int:
    from serviceperf import pipeline

    _, cfg, _ = _load(args)
    start = time.perf_counter()
    report = pipeline.validate(cfg)
    stop = pipeline.blocks(report, args.strict)
    pipeline.record(
        cfg, "validate", time.perf_counter() - start, report["status"], strict=args.strict
    )
    print(f"Report: {cfg.output_dir / 'quality.json'}")
    return 1 if stop else 0


def _print_kpis(results, log=print) -> None:
    from serviceperf import metrics

    width = max((len(r.kpi.name) for r in results), default=10)
    for r in results:
        if r.latest is None:
            log(f"  {r.kpi.name:{width}s}  no complete period yet")
            continue
        value = metrics.fmt_value(r.kpi, r.latest["value"])
        status = r.latest["status"]
        log(f"  {r.kpi.name:{width}s}  {r.latest['period_label']:>18s}  {value:>14s}  {status}")


def _cmd_kpis(args) -> int:
    from serviceperf import pipeline

    _, cfg, kpis = _load(args)
    results = _timed(cfg, "kpis", lambda: pipeline.kpis(cfg, kpis, log=lambda m: None))
    _print_kpis(results)
    print(f"Results: {cfg.output_dir / 'kpi_summary.json'}")
    return 0


def _cmd_impact(args) -> int:
    from serviceperf import pipeline

    _, cfg, kpis = _load(args)
    _timed(cfg, "impact", lambda: pipeline.impacts(cfg, kpis, simulate=not args.no_simulation))
    return 0


def _cmd_feedback(args) -> int:
    from serviceperf import pipeline

    _, cfg, _ = _load(args)
    _timed(cfg, "feedback", lambda: pipeline.themes(cfg))
    return 0


# --------------------------------------------------------------------------
# Everything in order
# --------------------------------------------------------------------------


def run_all(path: Path, strict=False, keep_going=False, simulate=True, log=print) -> int:
    from serviceperf import pipeline
    from serviceperf.config import load_config

    cfg, kpis = load_config(path)
    steps = {
        "ingest": lambda: pipeline.ingest(cfg, log=log),
        "validate": lambda: pipeline.validate(cfg, log=log),
        "kpis": lambda: pipeline.kpis(cfg, kpis, log=lambda m: None),
        "impact": lambda: pipeline.impacts(cfg, kpis, log=log, simulate=simulate),
        "feedback": lambda: pipeline.themes(cfg, log=log),
    }
    start = time.perf_counter()
    timings = {}
    status = "ok"
    for i, (name, step) in enumerate(steps.items(), start=1):
        log(f"[{i}/{len(steps)}] {name}")
        t = time.perf_counter()
        result = step()
        timings[name] = round(time.perf_counter() - t, 1)
        if name == "kpis":
            _print_kpis(result, log)
        log(f"  done in {timings[name]:.1f} s")
        if name == "validate" and pipeline.blocks(result, strict):
            status = result["status"]
            if not keep_going:
                log(
                    f"Stopped: the data quality status is '{status}'. Fix the data or the "
                    f"checks (see {cfg.output_dir / 'quality.json'}), or rerun with --keep-going"
                )
                pipeline.record(cfg, "run", time.perf_counter() - start, status, steps=timings)
                return 1
    pipeline.record(cfg, "run", time.perf_counter() - start, status, steps=timings)
    log(f"Finished in {time.perf_counter() - start:.1f} s. Outputs: {cfg.output_dir}")
    return 1 if status != "ok" else 0


def _cmd_run(args) -> int:
    path = _config_path(args)
    code = run_all(path, args.strict, args.keep_going, simulate=not args.no_simulation)
    print(f"Open the dashboard with: perf dashboard --config {path.as_posix()}")
    return code


# --------------------------------------------------------------------------
# Dashboard, demo and new projects
# --------------------------------------------------------------------------


def dashboard(
    path: Path, port: int = 8501, headless: bool = False, address: str = "localhost"
) -> int:
    if importlib.util.find_spec("streamlit") is None:
        raise RuntimeError("The dashboard needs Streamlit: pip install streamlit")
    from serviceperf.dashboard.theme import cli_flags

    app = Path(__file__).parent / "dashboard" / "app.py"
    cmd = [sys.executable, "-m", "streamlit", "run", str(app), "--server.port", str(port)]
    # Only this machine can open it unless --address says otherwise: the data may
    # not be public. A wildcard address (as in Docker) is still opened as localhost.
    host = "localhost" if address in ("localhost", "127.0.0.1", "0.0.0.0", "::") else address
    # Naming the browser address also keeps the dashboard offline: without it, a
    # headless Streamlit on a wildcard address asks checkip.amazonaws.com for
    # this machine's public IP to print it. The theme flags carry the palette and
    # turn off usage statistics.
    cmd += ["--server.address", address, "--browser.serverAddress", host, *cli_flags()]
    if headless:
        cmd += ["--server.headless", "true"]
    cmd += ["--", "--config", str(Path(path).resolve())]
    print(f"Starting the dashboard on http://{host}:{port} (Ctrl+C stops it)", flush=True)
    return subprocess.call(cmd)


def _cmd_dashboard(args) -> int:
    return dashboard(_config_path(args), args.port, args.headless, args.address)


def _cmd_docs(args) -> int:
    from serviceperf import kpidoc

    path, cfg, kpis = _load(args, check_files=False)
    out = Path(args.out) if args.out else cfg.output_dir
    for p in kpidoc.write(cfg, kpis, out, path.as_posix()):
        print(f"wrote {p}")
    return 0


def demo_root(target: Path) -> Path:
    """The folder holding configs/demo.yaml: this repository, or a copy of the packaged demo."""
    if DEMO_CONFIG.exists() and Path("data/sample").is_dir():
        return Path(".")
    if (target / DEMO_CONFIG).exists():
        return target
    packaged = resources.files("serviceperf") / "_demo"
    if not packaged.is_dir():
        raise RuntimeError(
            "The demo files are not installed. Run perf demo from a clone of the repository, "
            "or install the package from PyPI"
        )
    with resources.as_file(packaged) as src:
        shutil.copytree(src, target, dirs_exist_ok=True)
    print(f"Copied the demo config and sample data to {target}")
    return target


def _cmd_demo(args) -> int:
    from serviceperf import synth

    root = demo_root(Path(args.dir))
    epermit = root / "data" / "synthetic" / "epermit"
    if args.refresh or not (epermit / "truth.json").exists():
        print(f"Generating the synthetic ePermit service in {epermit}")
        synth.write(epermit)
    path = root / DEMO_CONFIG
    code = run_all(path, simulate=not args.no_simulation)
    if code == 0 and not args.no_dashboard:
        return dashboard(path, args.port, args.headless, args.address)
    return code


def _cmd_init(args) -> int:
    from serviceperf import starter

    paths = starter.init(Path(args.out), Path(args.data) if args.data else None, args.force)
    for p in paths:
        print(f"wrote {p}")
    print(f"Next: edit them, then run: perf run --config {paths[0].as_posix()}")
    return 0


# --------------------------------------------------------------------------
# Data
# --------------------------------------------------------------------------


def _cmd_download(args) -> int:
    from serviceperf import opendata

    keys = args.dataset or list(opendata.DATASETS)
    if args.file and len(keys) != 1:
        raise ValueError("--file tidies files for one dataset: name it with --dataset")
    for key in keys:
        print(f"Tidying {key} from {len(args.file)} file(s)" if args.file else f"Downloading {key}")
        opendata.download(
            key, Path(args.out), start=args.start, end=args.end, refresh=args.refresh,
            files=args.file,
        )  # fmt: skip
    return 0


def _cmd_synth(args) -> int:
    from serviceperf import synth

    paths = synth.write(Path(args.out), synth.SynthConfig(seed=args.seed))
    for name, path in paths.items():
        print(f"wrote {name}: {path}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="perf",
        description="Performance measurement, KPI dashboards and release impact analysis.",
    )
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="command", required=True, metavar="command")

    def with_config(name: str, help: str, func) -> argparse.ArgumentParser:
        s = sub.add_parser(name, help=help, description=help)
        s.add_argument(
            "--config", help="project config (default: project.yaml, then configs/demo.yaml)"
        )
        s.set_defaults(func=func)
        return s

    d = sub.add_parser("demo", help="run everything on the bundled sample and open the dashboard")
    d.add_argument("--dir", default="perf-demo", help="where to copy the demo outside the repo")
    d.add_argument("--port", type=int, default=8501)
    d.add_argument("--address", default="localhost", help="interface for the dashboard")
    d.add_argument("--headless", action="store_true", help="do not open a browser")
    d.add_argument("--no-dashboard", action="store_true", help="stop after the analysis")
    d.add_argument("--no-simulation", action="store_true", help="skip the impact simulation")
    d.add_argument("--refresh", action="store_true", help="regenerate the synthetic data")
    d.set_defaults(func=_cmd_demo)

    i = sub.add_parser("init", help="start a project for your own data")
    i.add_argument("--data", help="a CSV, TSV, Parquet or Excel file to build the config from")
    i.add_argument("--out", default=".", help="folder for project.yaml and kpis.yaml")
    i.add_argument("--force", action="store_true", help="overwrite existing files")
    i.set_defaults(func=_cmd_init)

    r = with_config("run", "ingest, validate, kpis, impact and feedback, in order", _cmd_run)
    r.add_argument("--strict", action="store_true", help="stop when a check is within tolerance")
    r.add_argument("--keep-going", action="store_true", help="carry on after failed checks")
    r.add_argument("--no-simulation", action="store_true", help="skip the impact simulation")

    with_config("ingest", "load the sources and build the DuckDB star schema", _cmd_ingest)
    v = with_config("validate", "run the data quality checks", _cmd_validate)
    v.add_argument("--strict", action="store_true", help="exit 1 when a check is within tolerance")
    with_config("kpis", "compute every KPI in the KPI file", _cmd_kpis)
    m = with_config("impact", "analyse the releases in the config", _cmd_impact)
    m.add_argument("--no-simulation", action="store_true", help="skip the simulation check")
    with_config("feedback", "find themes in free-text feedback", _cmd_feedback)
    b = with_config("dashboard", "open the Streamlit dashboard", _cmd_dashboard)
    b.add_argument("--port", type=int, default=8501)
    b.add_argument("--headless", action="store_true", help="do not open a browser")
    b.add_argument(
        "--address",
        default="localhost",
        help="interface to serve on (default: localhost; 0.0.0.0 shares it on your network)",
    )
    doc = with_config("docs", "write the KPI dictionary and data model as Markdown", _cmd_docs)
    doc.add_argument("--out", help="folder for kpis.md and data-model.md (default: output_dir)")

    dl = sub.add_parser("download", help="fetch the public demo datasets in full")
    dl.add_argument("--dataset", action="append", help="dataset key (repeatable; default: all)")
    dl.add_argument("--out", default="data/raw", help="output folder")
    dl.add_argument("--start", help="first date for datasets with a date window (YYYY-MM-DD)")
    dl.add_argument("--end", help="last date for datasets with a date window (YYYY-MM-DD)")
    dl.add_argument("--refresh", action="store_true", help="download again, ignoring saved pages")
    dl.add_argument(
        "--file",
        action="append",
        help="tidy a file saved by hand instead of downloading (repeatable; one --dataset)",
    )
    dl.set_defaults(func=_cmd_download)

    s = sub.add_parser("synth", help="generate the synthetic ePermit service data")
    s.add_argument("--out", default="data/synthetic/epermit", help="output folder")
    s.add_argument("--seed", type=int, default=42)
    s.set_defaults(func=_cmd_synth)
    return p


def main(argv: list[str] | None = None) -> int:
    import duckdb

    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (ValueError, FileNotFoundError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except duckdb.Error as exc:
        print(f"error: the database reported: {exc}", file=sys.stderr)
        return 2
    except PermissionError as exc:
        print(
            f"error: {exc}. If the dashboard or another program has the warehouse open, "
            "close it and try again",
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
