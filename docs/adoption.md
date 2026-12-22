# Adoption plan

This tool is only useful if people other than the author use it. This page names who it is for, what they would use it for, how a team would roll it out, and how the author will put it in front of them and learn from them.

## Target users and use cases

### Performance and analytics teams in government

Examples: ministry performance measurement units, digital service teams, municipal service improvement offices.

1. Keep one agreed, reviewed definition of every KPI, and publish the dictionary with each report.
2. Produce the monthly or quarterly performance pack, with status against service standards, from a scheduled `perf run` instead of a spreadsheet rebuilt by hand.
3. Evaluate a service release with the strongest design the situation allows, and report the uncertainty with the estimate.

### Service owners and program managers

1. See whether a service meets its standards, and which part of the service a change came from.
2. Read a plain-language account of each KPI without needing an analyst to interpret the chart.

### Nonprofits, students and researchers

1. Measure a program for funders from the spreadsheets they already keep, with a template of common KPIs.
2. Learn interrupted time series, A/B testing and STL on open data and on synthetic data where the true answer is known.

## Rolling it out in a team

| Phase | Weeks | What happens | Done when |
|---|---|---|---|
| Pilot | 1 to 2 | One service, one owner. Agree five KPIs from the templates, point `perf init` at an extract, tighten the checks with the data custodian | The owner signs off the KPI dictionary and the first run's quality report |
| Extend | 3 to 6 | More services in the same project, targets from published service standards, tolerances for known data defects, the export loaded into the team's Power BI model | The monthly pack comes from `perf run` on a schedule, and the Power BI measures match `kpi_values` |
| Embed | 7 onward | Every significant release gets an impact section before it ships; A/B tests where the platform allows; feedback themes from the exit survey | Release reviews quote the estimate and its interval, not a before-and-after chart |

Roles: the **KPI owner** agrees definitions and targets and answers for the numbers; the **analyst** maintains the config and runs; the **data custodian** approves the extracts and the checks; the **privacy officer** reviews any project that touches personal information (see [Data, privacy and governance](data.md)).

Measures of a successful rollout: time to produce the monthly pack; share of reported KPIs with a written definition, an owner and a target with a source; quality status of each run; number of releases evaluated with a confidence interval.

## Announce

- A LinkedIn post with a short screen recording: the overview, a drill-down that finds the 2024 channel recode, and the release impact page recovering the known effect.
- Posts where public-sector analysts gather: Alberta and Canadian open data and government analytics communities, and the Streamlit community gallery for the hosted demo.
- One article on the findings in Calgary's 311 data, with the method and its limits.

## Offer it to real organizations

- Approach one or two teams, for example a municipal 311 or contact centre team and a nonprofit that reports to funders, and offer a working session: run the tool on their own machine, on an extract they choose, with no data leaving their premises.
- Record what they needed and what got in the way as GitHub issues, tagged `user-feedback`.

## Track

| Signal | Where |
|---|---|
| Installs | PyPI download statistics |
| Interest | GitHub stars, forks, watchers; visits to the hosted demo |
| Use | Issues and discussions opened by people other than the author |
| Contribution | Pull requests from others; "good first issue" uptake |
| Citation | Zenodo DOI citations, mentions in reports and papers |

Review these monthly for the first six months and adjust the roadmap to what users ask for, not what is most interesting to build.
