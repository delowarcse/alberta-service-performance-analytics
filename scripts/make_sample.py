"""Build the small sample in data/sample/ from a full download in data/raw/.

The 311 call-centre and alis.alberta.ca files are small and copied whole. The
311 service requests (about two million rows) are reduced to a seeded simple
random sample of rows. Each sampled row gets sample_weight = 1 / fraction, so
the demo's counts estimate the real totals; rates and medians are estimates
too. Run after `perf download`:

    python scripts/make_sample.py --fraction 0.05
"""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

import numpy as np
import pandas as pd

SAMPLED = "calgary_311_requests"
COPIED = ("calgary_311_calls", "alis_web_traffic")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--raw", default="data/raw", help="folder with the full download")
    p.add_argument("--out", default="data/sample", help="folder for the sample")
    p.add_argument("--fraction", type=float, default=0.05, help="share of 311 requests to keep")
    p.add_argument("--seed", type=int, default=42)
    args = p.parse_args(argv)
    raw, out = Path(args.raw), Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    for key in COPIED:
        for suffix in (".parquet", ".provenance.json"):
            shutil.copyfile(raw / f"{key}{suffix}", out / f"{key}{suffix}")
        print(f"copied {key}")

    df = pd.read_parquet(raw / f"{SAMPLED}.parquet")
    keep = np.random.default_rng(args.seed).random(len(df)) < args.fraction
    sample = df[keep].reset_index(drop=True)
    sample["sample_weight"] = 1.0 / args.fraction
    path = out / f"{SAMPLED}.parquet"
    sample.to_parquet(path, index=False, compression="zstd")
    prov = json.loads((raw / f"{SAMPLED}.provenance.json").read_text("utf-8"))
    prov["sample"] = {
        "method": "simple random sample of rows, seeded",
        "fraction": args.fraction,
        "seed": args.seed,
        "rows_in_full_download": int(len(df)),
        "rows_in_sample": int(len(sample)),
        "sample_weight": 1.0 / args.fraction,
    }
    prov["rows"] = int(len(sample))
    prov["tidy_file"] = path.name
    (out / f"{SAMPLED}.provenance.json").write_text(json.dumps(prov, indent=2), "utf-8")
    print(f"sampled {SAMPLED}: {len(sample):,} of {len(df):,} rows ({path.stat().st_size:,} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
