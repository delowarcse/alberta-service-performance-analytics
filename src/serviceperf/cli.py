"""Command line interface: perf download | synth."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from serviceperf import __version__


def _cmd_download(args) -> int:
    from serviceperf import opendata

    keys = args.dataset or list(opendata.DATASETS)
    for key in keys:
        print(f"Downloading {key}")
        opendata.download(key, Path(args.out), start=args.start, end=args.end)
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
    sub = p.add_subparsers(dest="command", required=True)

    d = sub.add_parser("download", help="download the public demo datasets")
    d.add_argument("--dataset", action="append", help="dataset key (repeatable; default: all)")
    d.add_argument("--out", default="data/raw", help="output folder")
    d.add_argument("--start", help="first date for datasets with a date window (YYYY-MM-DD)")
    d.add_argument("--end", help="last date for datasets with a date window (YYYY-MM-DD)")
    d.set_defaults(func=_cmd_download)

    s = sub.add_parser("synth", help="generate the seeded synthetic digital service data")
    s.add_argument("--out", default="data/synthetic/epermit", help="output folder")
    s.add_argument("--seed", type=int, default=42)
    s.set_defaults(func=_cmd_synth)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (ValueError, FileNotFoundError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
