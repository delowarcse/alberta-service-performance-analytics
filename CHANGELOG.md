# Changelog

All notable changes to this project are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses [semantic versioning](https://semver.org/).

## [0.1.0] - Unreleased

### Added

- A KPI file in YAML that defines each KPI once, with its definition, formula, plain-language meaning, direction, target and tolerance, owner, data source, logic model stage and maturity, checked on load with clear error messages.
- A project config for CSV, TSV, Parquet and Excel files and DuckDB and SQLite tables, with facts, dimensions, quality checks, releases and feedback.
- Data quality checks with pandera: schema, completeness, validity, uniqueness and freshness, with tolerances for known defects, reported in the dashboard and as JSON and CSV.
- A DuckDB star schema with conformed dimensions and a contiguous date dimension, exported as Parquet and CSV for Power BI.
- KPI computation: ratios of sums and medians, complete and mature periods, status against target, change on the previous period and the year before, STL decomposition, Theil-Sen trend with the Mann-Kendall test, the F-test for stable seasonality, flags for unusual periods, and breakdowns by dimension.
- Release impact analysis: before and after, interrupted time series and A/B testing with confidence intervals, power, the minimum detectable effect and a sample ratio check, plus a simulation of interval coverage.
- Feedback themes: masking of contact details, TF-IDF and average-linkage clustering, a test across groups, evaluation against known themes, and opt-in theme naming with Claude.
- Downloads of Calgary 311 service requests, 311 contact centre statistics and alis.alberta.ca web traffic, with provenance, and a fallback for files saved by hand.
- A synthetic ePermit service with a known release effect and planted feedback themes.
- `perf init`, which writes a starting config for any table, with templates for volume, completion rate, wait time, satisfaction and cost per transaction.
- `perf docs`, which writes the KPI dictionary and data model pages from the config.
- A Streamlit dashboard with plain-language panels, light and dark themes, and an entry point for Streamlit Community Cloud.
- The `perf` command line tool, a documentation site, a Power BI guide with DAX measures, check scripts for the methods and the export, a Dockerfile and CI.
