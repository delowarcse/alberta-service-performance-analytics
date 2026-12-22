"""Entry point for the hosted demo on Streamlit Community Cloud.

Community Cloud starts from a fresh clone with no results in it, so the first
visit generates the synthetic ePermit data and runs the whole pipeline on the
bundled sample (about half a minute); later visits reuse those results. On
your own machine, use `perf demo` or `perf dashboard` instead.
"""

from pathlib import Path

import streamlit as st

from serviceperf import pipeline, synth
from serviceperf.cli import run_all
from serviceperf.config import load_config
from serviceperf.dashboard.app import main

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "configs" / "demo.yaml"


@st.cache_resource(show_spinner="First visit: building the demo results (about half a minute)")
def prepare() -> Path:
    epermit = ROOT / "data" / "synthetic" / "epermit"
    if not (epermit / "truth.json").exists():
        synth.write(epermit)
    cfg, _ = load_config(CONFIG, check_files=False)
    if not pipeline.outputs_ready(cfg) and run_all(CONFIG) != 0:
        raise RuntimeError("The demo pipeline did not finish: see the app's logs.")
    return CONFIG


main(prepare())
