# alberta-service-performance-analytics

A performance measurement framework, KPI dashboard and release impact analysis for public services, demonstrated on Alberta open data.

![The dashboard overview: KPI cards with targets and status](img/overview-light.png)

## What it does

- **Defines KPIs once.** Every KPI lives in one YAML file with its definition, formula, plain-language meaning, target, owner, data source and logic model stage. The same file computes the numbers, builds the dashboard and writes the [KPI dictionary](kpis.md).
- **Builds a clean, checked data model.** Sources (CSV, Parquet, Excel, DuckDB or SQLite) are loaded into a DuckDB star schema after checks for completeness, validity and freshness. The tables are exported as CSV and Parquet for Power BI.
- **Reads trends honestly.** Each KPI gets its latest status against target, comparisons with the previous period and a year earlier, a seasonally adjusted trend, the yearly pattern, and flags for unusual periods. Periods too recent to be final are marked provisional.
- **Measures what a release changed.** Before and after, interrupted time series and an A/B test, each with a 95% confidence interval, a power calculation and a check on the traffic split. On synthetic data with a known effect, a simulation shows how often each method's interval contains the truth.
- **Finds themes in feedback.** Free-text comments are grouped by the words they share, offline, after masking anything that looks like contact details. Naming themes with Claude is optional and off by default.
- **Explains itself.** Every chart in the Streamlit dashboard has a summary in plain language and a table view.

## Where to start

| If you want to | Read |
|---|---|
| Run the demo in a few minutes | [Getting started](getting-started.md) |
| Measure your own service | [Use your own data](tutorial-own-data.md), then [Configuration](configuration.md) |
| Understand the measurement approach | [Performance framework](framework.md) and [KPI dictionary](kpis.md) |
| Check how the numbers are made | [Methods](methods.md) |
| See what it found in Alberta open data | [Results](results.md) |
| Use the outputs in Power BI | [Power BI](powerbi.md) |
| Know where the data comes from and how privacy is handled | [Data, privacy and governance](data.md) |
| Plan a rollout in a team | [Adoption plan](adoption.md) |

## Status

Version 0.1.0, developed and tested on Python 3.12 on Windows; the CI workflow runs the tests on Python 3.10, 3.11 and 3.12 on Linux. See the [changelog](https://github.com/delowarcse/alberta-service-performance-analytics/blob/main/CHANGELOG.md) and the [known limits](performance.md).
