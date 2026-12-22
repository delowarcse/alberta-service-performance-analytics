# FAQ

**Is `perf` the Linux performance tool?** No. The install adds two equivalent commands, `perf` and `serviceperf`. If the Linux tool of the same name is on your path first, use `serviceperf`, or `python -m serviceperf`.

**Do I need to write Python?** No. A project is two YAML files and a few commands. KPI expressions are short SQL aggregates such as `sum(requests)` or `median(days_to_close)`; [Configuration](configuration.md) has the rest.

**Does it send my data anywhere?** No. Everything runs on your machine. Only two things use the network, and only when you ask: `perf download`, which fetches the public demo datasets, and theme naming with Claude, which is off unless you set `summarizer: anthropic`, install the `anthropic` extra and set an API key. Even then it sends only each theme's top terms and a few masked example comments.

**Are the demo's targets official?** No. The datasets' publishers set no targets in them, so each demo target is an illustrative service standard, and its note says so. The KPI owners are illustrative roles too.

**Why is last month missing from a KPI?** A period is reported only once it is complete (the data covers all of it) and mature (enough time has passed for its value to be final). The share of requests closed within 30 days for November cannot be known until the end of December. Recent periods appear on the trend chart as dashed, provisional values.

**Why do the demo's 311 numbers differ from the results page?** The demo uses a 5% random sample of the 311 requests, weighted up, so that it runs in seconds. [Results](results.md) compares the two; report from the full data.

**What data sources can it read?** CSV, TSV, Parquet and Excel files, and tables in DuckDB or SQLite databases. For other databases, export the table to Parquet or CSV first.

**How do I add a KPI?** Add an entry to the KPI file, run `perf kpis` to compute it, and `perf docs` to regenerate its documentation. The dashboard picks it up on the next load.

**Can I evaluate a release without an A/B test?** Yes. The interrupted time series and the before and after comparison need only the KPI's daily numerator and denominator around the release. They cannot rule out that something else changed at the same time; [Methods](methods.md) shows how much less reliable they are on data where the truth is known.

**Why weekly bins for the time series model?** Daily errors in a rate are correlated from one day to the next, and in samples of this size the usual correction leaves the intervals too narrow: on 200 simulated releases, daily data gave 88.5% coverage for a nominal 95%, and weekly bins 94.0%. `frequency: day` is available.

**A month is flagged as unusual. Is something wrong?** Maybe. A flag means the value is further from the trend and season than chance would usually explain. On clean simulated series, about one period in 250 is flagged anyway. Check the data for that month (a recode, a missing extract, a holiday) before acting on it.

**Why does `n_themes: auto` choose a number I would not?** Choosing the number of themes is a judgment the data does not settle. `auto` cuts the tree at its largest gap; on the synthetic survey it chose 9 where 7 were planted. Use it as a starting point, read each theme's examples, then set `n_themes`.

**Can I use it with Power BI?** Yes. `perf ingest` exports the star schema as Parquet and CSV, and [Power BI](powerbi.md) gives a DAX measure for every demo KPI.

**Does it handle fiscal years?** Yes. `fiscal_year_start_month` (April by default) drives the fiscal quarter and year in the date dimension and in KPIs reported by `fiscal_quarter` or `fiscal_year`.

**How do I cite it?** Use the citation in `CITATION.cff`, or the "Cite this repository" button on GitHub.
