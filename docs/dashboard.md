# Dashboard

```bash
perf dashboard --config configs/demo.yaml
```

The dashboard reads the outputs of `perf run`; it computes nothing itself, so it opens instantly and shows exactly what the outputs hold. After a new run, reload the page.

| Option | Default | Meaning |
|---|---|---|
| `--port` | 8501 | The port to serve on |
| `--headless` | off | Do not open a browser |
| `--address` | `localhost` | The network interface. Only this computer can open the dashboard unless you pass `--address 0.0.0.0`, which shares it with your network: the data may not be public, so that is a choice to make deliberately |

Streamlit's usage statistics are switched off, and the toolbar hides the deploy button.

## Pages

Every chart has a summary in plain language and a table view, and every status is shown with an icon and a word as well as a colour.

**Overview.** One card per KPI, grouped by service: the latest value, its change on the previous period, a sparkline of the last 12 periods and its status against target. A sentence above the cards names the KPIs that are short of target.

![Overview](img/overview-light.png)

**Trends.** One KPI over time with its target, provisional periods drawn dashed and unusual periods ringed, and the trend and seasonality in words. Link straight to a KPI with `?kpi=`, for example `http://localhost:8501/trends?kpi=answer_rate`.

![Trends](img/trends-light.png)

**Drill-down.** The latest period by agency, channel, device or any other breakdown of the KPI, worst first, and the trends of the largest members. Members with too few cases to rank are left out, and the page says how many. It also takes `?kpi=`.

![Drill-down](img/drill-down-light.png)

**Release impact.** The interrupted time series around the release, the three estimates side by side with their intervals, the A/B test with its power and sample ratio check, and, for synthetic data, how often each method's interval contained the true effect.

![Release impact](img/impact-light.png)

**Feedback themes.** Each theme with its share and example comments, the change in theme shares between groups (such as the old and new form) with a chi-square test, and the themes by month.

![Feedback themes](img/feedback-light.png)

**Data quality.** The status of every check, completeness of every column, freshness of every source, and a sentence on what needs attention.

![Data quality](img/quality-light.png)

**KPI dictionary.** The logic model and every definition, with a CSV download.

![KPI dictionary](img/kpi-dictionary-light.png)

## Light and dark mode

The dashboard follows the browser's setting, and Streamlit's settings menu switches it. Dark mode uses its own palette, not an inverted copy of the light one:

![Overview in dark mode](img/overview-dark.png)

The palette lives in `src/serviceperf/dashboard/theme.py`. `perf dashboard` passes it to Streamlit as flags, and `.streamlit/config.toml`, which the hosted demo reads, is written from the same file:

```bash
python -m serviceperf.dashboard.theme .streamlit/config.toml
```

A test fails if the two disagree.

## The hosted demo

`app/streamlit_app.py` is the entry point for Streamlit Community Cloud. On the first visit it generates the synthetic data and runs the demo pipeline, which takes about half a minute; later visits reuse the results. To deploy a copy:

1. Fork the repository on GitHub.
2. At [share.streamlit.io](https://share.streamlit.io), create an app from the fork, with `app/streamlit_app.py` as the main file.
3. Deploy. Community Cloud installs `requirements.txt`, which installs this package and its dependencies.

The hosted demo shows only public and synthetic data. Do not deploy a project with non-public data to a public service.

## Screenshots

The images on this page are taken by `scripts/screenshots.py`, which drives an installed Edge or Chrome with Playwright:

```bash
pip install playwright
perf dashboard --config configs/demo.yaml --headless --port 8501
python scripts/screenshots.py --url http://localhost:8501          # --channel chrome if Edge is not installed
```
