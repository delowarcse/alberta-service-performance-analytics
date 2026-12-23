# Data, privacy and governance

## Sources

| Dataset | Publisher | Licence | Coverage used | Downloaded |
|---|---|---|---|---|
| [311 Service Requests](https://data.calgary.ca/Services-and-Amenities/311-Service-Requests/iahh-g8bj) | The City of Calgary | [Open Government Licence - City of Calgary](https://data.calgary.ca/stories/s/u45n-7awa/) | 2,009,686 requests made from January 1, 2023 to November 30, 2026 | December 22, 2026 |
| [311 Call Center Daily Statistics](https://data.calgary.ca/d/rz7i-fryz) | The City of Calgary | Open Government Licence - City of Calgary (the portal's terms; the dataset lists no licence of its own) | 1,376 rows: four queues, November 17, 2025 to December 20, 2026 | December 22, 2026 |
| [alis.alberta.ca Web Traffic](https://open.alberta.ca/opendata/alis-alberta-ca-web-traffic) | Government of Alberta | [Open Government Licence - Alberta](https://open.alberta.ca/licence) | 46 fiscal quarters, 2015-16 Q1 to 2026-27 Q2 | December 22, 2026 |

Contains information licensed under the Open Government Licence - City of Calgary. Contains information licensed under the Open Government Licence - Alberta.

`perf download` fetches all three through the publishers' open data APIs and writes, next to each file, a provenance record with the source URL, the licence, the download time, the row count and a SHA-256 checksum of the raw file. An interrupted download resumes from the pages already saved.

If the automatic download is not possible, save the data by hand and let `perf download` tidy it. For the City of Calgary datasets, open the API query in a browser (the `source_url` in the provenance files in `data/sample/`, adding `&$offset=50000`, `&$offset=100000` and so on for each further page of 50,000 rows) and save each page as CSV; the portal's Export button renames the columns, so use the API query. For alis.alberta.ca, download the XLSX workbook from the dataset page. Then:

```bash
perf download --dataset calgary_311_calls --file rz7i-fryz.csv
perf download --dataset calgary_311_requests --file page1.csv --file page2.csv   # and so on
perf download --dataset alis_web_traffic --file alis-web-traffic.xlsx
```

The provenance record then lists the files saved by hand. The repository commits only the small extracts in `data/sample/`, described in its README; the full download is about 600 MB and stays out of version control.

**The ePermit service is synthetic.** `perf synth` generates a fictional online permit renewal from a seed: 357,421 sessions from January 2025 to June 2026, an exit survey with free-text comments, monthly costs, an A/B test in September 2025 and a release on October 1, 2025 with a known effect. It describes no real service or person, and exists so that the methods can be checked against a known answer.

## Privacy by design

- **No personal information is collected.** The 311 download asks the API for eight columns: request id, dates, status, channel, service, responsible agency and community. Addresses, coordinates and any free text are never downloaded. The contact centre and website data are aggregate counts.
- **Synthetic comments only.** The only free text in the demo is synthetic. In a real deployment, survey comments can contain names, emails or phone numbers. The feedback step masks anything that looks like an email address, phone number, postal code or long number before a comment is shown or stored as an example.
- **Offline by default.** Every step runs on the local machine with no network access, except `perf download`, which only fetches the public datasets.
- **External AI is opt-in and minimal.** Naming feedback themes with Claude happens only with `summarizer: anthropic` in the config, the `anthropic` extra installed and an API key set. It sends only each theme's top terms and a few masked example comments, never the comments file, and the run continues without it if the call fails.
- **Local dashboard.** `perf dashboard` serves on `localhost` unless told otherwise, and Streamlit's usage statistics are switched off.
- **Small numbers.** The drill-down leaves out members with fewer than 30 cases in a ratio's denominator. That stops noisy rankings; it is not a disclosure control. Publishing breakdowns of sensitive data needs the custodian's own suppression rules applied as well.

## Governance

This project does not give legal advice. For a team in Alberta adapting it to non-public data, these are the questions to settle first, with the program's access and privacy officers:

- **Authority and purpose.** Public bodies collect and use personal information under the Protection of Privacy Act (POPA) and answer access requests under the Access to Information Act (ATIA), which in 2025 replaced the Freedom of Information and Protection of Privacy Act. Performance measurement should use the least identifying data that answers the question: aggregates where they suffice, de-identified records where they do not.
- **A privacy impact assessment** where personal information is involved, before the data is loaded.
- **Data minimisation in the config.** The project config lists every column used. Keep identifiers out of `facts`, so they never reach the warehouse, the export or the dashboard.
- **Where it runs.** Keep the dashboard on `localhost` or an internal server; never deploy a project with non-public data to a public hosting service such as Streamlit Community Cloud.
- **Third-party processing.** Leave `summarizer` off for any data that has not been cleared for an external service.
- **Definitions under change control.** The KPI file is the agreed definition of each KPI. Changes go through review like code, and the generated [KPI dictionary](kpis.md) records what each number means at each version.
- **Records of each run.** `run_log.jsonl` records every command, when it ran, how long it took and its outcome, and `quality.json` records the data checks behind every set of results.
