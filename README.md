# alberta-service-performance-analytics

[![CI](https://github.com/delowarcse/alberta-service-performance-analytics/actions/workflows/ci.yml/badge.svg)](https://github.com/delowarcse/alberta-service-performance-analytics/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](pyproject.toml)
[![Docs](https://img.shields.io/badge/docs-mkdocs-blue.svg)](https://delowarcse.github.io/alberta-service-performance-analytics/)

A performance measurement framework, KPI dashboard and release impact analysis for public services, built on Alberta open data. Define each KPI once in plain YAML; the tool checks the data, computes the KPIs with their trends and targets, measures what a service change achieved, and explains every chart in plain language.

**Try it online:** the hosted demo is being deployed to Streamlit Community Cloud. Until it is, `perf demo` runs the same dashboard on your computer in about half a minute.

## Why this matters

Public services report performance constantly, but the numbers are often rebuilt by hand each month, defined slightly differently in each report, and read without their uncertainty, so a seasonal dip gets mistaken for decline and a new feature gets credit for a change that was already under way. Alberta's ministries and municipalities measure services against standards and business plan targets, and decisions about staffing and digital investment rest on those numbers. A framework that defines each measure once, checks the data before computing anything, separates signal from season, and evaluates releases with methods whose error rates are known makes those decisions better informed and the reporting cheaper to produce.

## What it does

- **One KPI dictionary.** Each KPI has a definition, formula, plain-language meaning, direction, target with tolerance, owner, data source and logic model stage, in one YAML file that drives the computation, the dashboard and the published [KPI dictionary](docs/kpis.md).
- **Checked data.** Sources load into a DuckDB star schema after checks for completeness, validity and freshness, with tolerances for known defects. The tables export as Parquet and CSV for Power BI.
- **Honest trends.** Status against target, comparisons with the previous period and the year before, a seasonally adjusted trend, the yearly pattern, and flags for unusual periods. Periods too recent to be final are marked provisional.
- **Release impact.** Before and after, interrupted time series and A/B testing, each with a 95% confidence interval, plus power and a check on the traffic split, validated against a known effect.
- **Feedback themes.** Free-text comments grouped by the words they share, offline, after masking contact details. Naming themes with Claude is optional and off by default.
- **Reusable.** `perf init --data your-file.csv` writes a starting config for any service, with templates for volume, completion rate, wait time, satisfaction and cost per transaction.

![The dashboard overview: KPI cards with status against target](docs/img/overview-light.png)

More pages, including trends, drill-down, release impact and data quality, are in [the dashboard guide](docs/dashboard.md).

## Quick start

Python 3.10 or later.

```bash
git clone https://github.com/delowarcse/alberta-service-performance-analytics
cd alberta-service-performance-analytics
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
perf demo
```

`perf demo` generates the synthetic ePermit service, runs every step on the bundled sample, and opens the dashboard at http://localhost:8501. It needs no credentials or network and takes about half a minute on a 2015 quad-core desktop. On Linux and macOS, `make demo` does the same. With Docker: `docker build -t serviceperf .` then `docker run --rm -p 8501:8501 serviceperf`.

To measure your own service, follow the [ten-minute tutorial](docs/tutorial-own-data.md):

```bash
perf init --data your-file.csv     # writes project.yaml and kpis.yaml
perf run --config project.yaml     # ingest, validate, kpis, impact, feedback
perf dashboard --config project.yaml
```

## The KPIs

The demo measures four services with 17 KPIs. In plain language:

| KPI | What it tells you |
|---|---|
| 311 service requests | How many times residents asked the City to fix, check or explain something through 311 |
| 311 requests closed within 30 days | Of the problems residents reported, how many the City resolved within a month |
| Median days to close a 311 request | How long a typical request takes to be resolved; half take less time and half take more |
| Share of 311 requests made in the app | How many residents chose the self-service app over calling or other channels |
| Calls offered to 311 | How many people phoned the City for help |
| Share of calls answered | Of the people who phoned, how many got through to a person |
| Share of calls abandoned | How many callers gave up before anyone answered |
| Average speed of answer | How long a caller who got through typically waited |
| alis.alberta.ca sessions | How many visits the province's career information site received |
| Share of alis.alberta.ca sessions from Alberta | How much of the site's traffic comes from the Albertans it is built for |
| Pages viewed per alis.alberta.ca session | How many pages a typical visitor looks at |
| ePermit sessions | How many visits the online service received |
| ePermit completion rate | Of the people who began the online form, how many finished it |
| ePermit form errors per start | How often the form stopped people with an error message |
| Median minutes to complete an ePermit renewal | How much of a person's time a typical renewal takes |
| ePermit satisfaction score | How satisfied the people who answered the exit survey were, out of 5 |
| ePermit cost per completed renewal | What each finished online renewal costs to deliver |

ePermit is a fictional service with synthetic data, there to test the methods against a known answer. The targets are illustrative, not official.

## Method

- **Framework.** A logic model places each KPI as an input, activity, output or outcome; each states its definition, owner, target and maturity. See [Performance framework](docs/framework.md).
- **KPIs.** Ratios divide sums, never average rates. A period is reported only when complete and mature. Breakdowns leave out rates on fewer than 30 cases.
- **Trend and season.** STL decomposition, a Theil-Sen trend with a Mann-Kendall test on seasonally adjusted values, the F-test for stable seasonality, and robust z-scores of the remainder for unusual periods. On simulated series, 0.41% of clean periods were flagged and 95.8% of 6-standard-deviation outliers found.
- **Release impact.** Before and after on weekly blocks; segmented regression on weekly bins around the release; a two-proportion A/B test with power and a sample ratio check.
- **Feedback.** TF-IDF and average-linkage clustering of distinct comments, with masking, a chi-square test across groups and evaluation against planted themes.

Details, references and the checks behind each choice are in [Methods](docs/methods.md).

## Results

From the complete open data, downloaded December 22, 2026 (2,009,686 Calgary 311 requests, plus the 311 contact centre and alis.alberta.ca), and the synthetic ePermit service. Of the 11 KPIs with a target, 8 met it in the latest period, 2 were near it and 1 missed it.

- **The 311 contact centre fell behind in summer 2026, then recovered.** Inbound calls rose from 44,190 in April to 64,536 in June; the share answered fell from 97.9% to 83.5% in July and the average wait rose from 15 to 94 seconds. By September 95.5% were answered.
- **Fewer 311 requests are closed within 30 days than in 2023.** 90.0% in 2023, 87.9% in 2024, 87.8% in 2025 and 88.1% from January to October 2026, falling about 0.4 points a year after allowing for the season. The median request is closed faster, in 2.0 days by September 2026.
- **Self-service has stalled.** 16.7% of requests came through the app in November 2026, with no clear trend since 2023, against an illustrative goal of 25%.
- **alis.alberta.ca now gets more sessions from outside Canada than from Alberta.** The share of sessions from Alberta fell from 75.2% in 2015-16 to 41.7% in the first half of 2026-27, while international sessions rose from 9.3% to 47.0%.
- **Two recodings in the 311 data would mislead a naive trend.** Requests recorded as made by phone fell from 10,243 in April 2024 to none from October 2024 while "Other" rose by about as much, which points to a change in coding rather than in how residents contact the City. And 23 agency names, with 151,193 requests between them, are not used after May 2023 because their work moved to new names.
- **The methods recover a known effect.** The synthetic release raised completion by exactly 6.0 points. The A/B test estimated +6.1 (95% CI 4.1 to 8.1), the interrupted time series +8.0 (5.2 to 10.7) and before and after +7.0 (5.7 to 8.3). Over 200 simulated releases their intervals contained the truth 96.5%, 94.0% and 91.5% of the time. The feedback themes agreed with the seven planted themes with an adjusted Rand index of 0.970.

Reproduce:

```bash
perf download                         # about 35 minutes; the full open data
perf synth
perf run --config configs/full.yaml   # under a minute
python scripts/findings.py outputs/full
python scripts/check_methods.py       # the simulation checks of the flags
```

Every figure is in [Results](docs/results.md), with how close the demo's 5% sample comes to the full data.

## Data

| Dataset | Publisher | Licence |
|---|---|---|
| [311 Service Requests](https://data.calgary.ca/Services-and-Amenities/311-Service-Requests/iahh-g8bj) | The City of Calgary | [Open Government Licence - City of Calgary](https://data.calgary.ca/stories/s/u45n-7awa/) |
| [311 Call Center Daily Statistics](https://data.calgary.ca/d/rz7i-fryz) | The City of Calgary | Open Government Licence - City of Calgary |
| [alis.alberta.ca Web Traffic](https://open.alberta.ca/opendata/alis-alberta-ca-web-traffic) | Government of Alberta | [Open Government Licence - Alberta](https://open.alberta.ca/licence) |

All three were downloaded on December 22, 2026. Contains information licensed under the Open Government Licence - City of Calgary. Contains information licensed under the Open Government Licence - Alberta.

`perf download` fetches them and records a provenance file with the URL, licence, download time and checksum; `perf download --file` tidies files saved by hand if the automatic download is not possible. The repository commits only small extracts in [data/sample](data/sample/README.md). The ePermit service is synthetic, generated from a seed by `perf synth`, and describes no real service or person.

## Governance and privacy

- **No personal information.** The 311 download requests eight columns: id, dates, status, channel, service, agency and community. Addresses, coordinates and free text are never fetched; the other sources are aggregate counts.
- **Offline by default.** Every step runs locally. The dashboard serves on localhost only, with usage statistics off. Comments are masked for emails, phone numbers, postal codes and long numbers before they are shown.
- **External AI is opt-in.** Theme naming with Claude runs only when configured, with a key, and sends only top terms and a few masked examples.
- **Alberta context.** For non-public data, a team would settle authority, purpose and a privacy impact assessment with its access and privacy officers under the Protection of Privacy Act and the Access to Information Act, keep identifiers out of the star schema, and never deploy such a project to a public host. This project gives no legal advice. See [Data, privacy and governance](docs/data.md).

## Limitations and next steps

- The demo's targets and owners are illustrative, and the ePermit service is synthetic.
- Ratio KPIs divide sums; survey-weighted estimators with design effects need their own expressions.
- The interrupted time series and before and after cannot rule out other changes at the release date; only the A/B test removes that confounding.
- Feedback themes group shared words, so the same complaint in different words can split across themes.
- Everything runs on one machine; see [Performance](docs/performance.md) for measured limits.
- Next: scheduled runs with alerts when a KPI moves out of tolerance; synthetic control for releases without an experiment; quality checks on KPI definitions themselves.

## Documentation

Full documentation, including the configuration reference, Power BI measures and an adoption plan: https://delowarcse.github.io/alberta-service-performance-analytics/

## Author

Delowar Hossain, PhD. [linkedin.com/in/delowar-hossain-phd-2bb479b9](https://www.linkedin.com/in/delowar-hossain-phd-2bb479b9)

Licensed under the [MIT licence](LICENSE). To cite this work, see [CITATION.cff](CITATION.cff).
