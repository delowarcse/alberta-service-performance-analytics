# Performance

Measured on a 2015 desktop: Intel Core i7-6700 (4 cores), 32 GB of memory, Windows 10, Python 3.12.

| Run | Rows | `perf run` | Peak memory |
|---|---|---|---|
| Demo (`configs/demo.yaml`) | 100,072 sampled 311 requests, 1,376 call centre rows, 46 quarters, 357,421 synthetic sessions | 24 to 27 seconds | 0.3 GB |
| Full (`configs/full.yaml`) | 2,009,686 311 requests and the same other sources | 35 to 39 seconds | 1.4 GB |

Times are the range over three runs. On the full data the slowest run took: ingest 8.5 s, validate 8.0 s, KPIs 10.4 s, impact 10.8 s, feedback 1.5 s. Each run's timings are in `run_log.jsonl`. Peak memory is the process's peak working set, with the pipeline run in one process.

## Where the time goes

- **Ingest** reads each source into DuckDB, builds the star schema and writes the export. DuckDB does the heavy lifting in compiled code and can spill to disk, so this step scales well past the demo.
- **Validate** checks the columns named in `checks` with pandera, which loads those columns into memory. For a source of tens of millions of rows, check fewer columns, or put the checks in `rules`, which run inside DuckDB.
- **KPIs** run one SQL query per KPI, period length and breakdown. A breakdown with many members, such as 745 services over 47 months, makes a large table of results: the full run's `kpi_dimensions` has 172,730 rows.
- **Impact** is dominated by the simulation, which re-runs every method on 200 synthetic datasets. `perf run --no-simulation` skips it; it applies only to synthetic data with a known effect.
- **Feedback** compares every pair of distinct comments, so its memory grows with the square of their number. It clusters at most `max_distinct` (default 3,000; at most 20,000) distinct comments, and the rest join the theme they are closest to. The distance matrix takes 72 MB at 3,000 and 3.2 GB at 20,000, and is copied more than once while the tree is built.

## Known limits

- **One machine.** Everything runs in one process on one computer. Data that does not fit DuckDB on a single machine needs aggregating upstream first.
- **Ratios of sums only.** A ratio KPI divides a sum by a sum. A KPI that needs a different estimator, such as a survey-weighted mean with design effects, needs its own expression.
- **Daily facts at most.** The finest period is a day; intraday measures such as calls by hour need the day as the period, or a pre-aggregated source.
- **Release impact needs a ratio KPI** with a numerator and denominator per day, and at least 14 days on each side of the release.
- **The dashboard reads outputs.** It shows the last run, and holds every output in memory: a few megabytes for the demo and the full data alike.
