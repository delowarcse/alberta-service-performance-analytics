# Getting started

## Install

Python 3.10 or later.

```bash
git clone https://github.com/delowarcse/alberta-service-performance-analytics
cd alberta-service-performance-analytics
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
```

Once a release is published to PyPI, `pip install alberta-service-performance-analytics` installs the same package, with the demo data bundled. The install puts two equivalent commands on your path, `perf` and `serviceperf`; use `serviceperf` if `perf` clashes with the Linux profiling tool of the same name.

## Run the demo

```bash
perf demo
```

This generates the synthetic ePermit service, runs every step on the bundled sample and opens the dashboard at <http://localhost:8501>. It needs no keys and no network, and takes about half a minute on a 2015 quad-core desktop. `perf demo --no-dashboard` stops after the analysis; `make demo` does the same as `perf demo` on Linux and macOS.

The demo measures four services with one KPI dictionary:

| Service | Data | KPIs |
|---|---|---|
| Calgary 311 service requests | City of Calgary open data, a 5% random sample of January 2023 to November 2026, each row weighted by 20 | 4 |
| Calgary 311 contact centre | City of Calgary open data, daily statistics by queue, November 2025 to December 2026 | 4 |
| alis.alberta.ca career website | Government of Alberta open data, web traffic by fiscal quarter, 2015-16 to 2026-27 | 3 |
| ePermit renewal | Synthetic: a fictional online service with a release on October 1, 2025 whose true effect is known | 6 |

[Data, privacy and governance](data.md) lists the sources, licences and download dates.

## The commands

`perf demo` runs these for you. Each takes `--config` (default: `project.yaml` in the current folder, then `configs/demo.yaml`).

| Command | What it does |
|---|---|
| `perf init` | Starts a project: writes `project.yaml` and `kpis.yaml`, filled in from a data file with `--data` |
| `perf run` | Runs ingest, validate, kpis, impact and feedback in order |
| `perf ingest` | Loads the sources and builds the DuckDB star schema and the Power BI export |
| `perf validate` | Runs the data quality checks and writes the quality report |
| `perf kpis` | Computes every KPI in the KPI file |
| `perf impact` | Analyses the releases in the config |
| `perf feedback` | Finds themes in free-text feedback |
| `perf dashboard` | Opens the Streamlit dashboard |
| `perf docs` | Writes the KPI dictionary and data model as Markdown |
| `perf download` | Fetches the public demo datasets in full |
| `perf synth` | Generates the synthetic ePermit service |

Exit codes: 0 when the command worked; 1 when the data failed a quality check (or, with `--strict`, came within tolerance of failing); 2 for an error in the config, the data files or the command. `perf run` stops after a failed check unless you add `--keep-going`.

## The outputs

Everything goes to the `output_dir` of the config (`outputs/demo` for the demo):

| File | Holds |
|---|---|
| `kpi_summary.json` | Each KPI's latest value and status, comparisons, trend, seasonality, unusual periods and a plain-language summary |
| `kpi_values.parquet`, `.csv` | Every KPI for every period, with numerator, denominator, flags and status |
| `kpi_dimensions.parquet`, `.csv` | Every KPI by each of its breakdowns (agency, channel, device and so on) |
| `quality.json` and `quality_*.csv` | Every check, the completeness of every column, and the freshness of every source |
| `impact.json`, `impact_<n>_series.csv` | The release impact estimates, and the weekly series behind the time series chart |
| `feedback.json`, `feedback_*.csv`, `.parquet` | The themes, their examples, each comment's theme and the themes by month |
| `warehouse.duckdb` | The star schema, queryable with DuckDB |
| `export/` | Every fact and dimension table as Parquet and CSV, and `schema.json` with the relationships |
| `run_log.jsonl` | One line per command run: when, how long, and the outcome |

## Open the dashboard

```bash
perf dashboard --config configs/demo.yaml
```

It serves on <http://localhost:8501> and only this computer can open it. [Dashboard](dashboard.md) explains the pages and the options.

## The full data

The demo uses a 5% sample of the 311 requests so that it runs in seconds from a fresh clone. The findings in [Results](results.md) come from the complete download:

```bash
perf download                          # about 35 minutes; writes data/raw/
perf synth
perf run --config configs/full.yaml    # under a minute
python scripts/findings.py outputs/full
```

## Docker

```bash
docker build -t serviceperf .
docker run --rm -p 8501:8501 serviceperf
```

The container runs the demo and serves the dashboard on <http://localhost:8501>.
