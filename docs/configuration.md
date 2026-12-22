# Configuration

A project is two YAML files: the **project config**, which names the data, the checks it must pass, the star schema built from it and any analyses, and the **KPI file**, which defines every KPI. `perf init` writes both; `configs/demo.yaml` and `configs/kpis.yaml` are a complete worked example.

Relative paths start from the folder of the file they are in. Unknown settings are errors, so a misspelling is caught rather than ignored. Names of sources, facts, dimensions, measures and KPIs use lower case letters, digits and underscores, starting with a letter.

## Project config

| Setting | Required | Default | Meaning |
|---|---|---|---|
| `project` | yes | | The project's name, shown on the dashboard |
| `description` | | | One or two sentences about what is measured |
| `output_dir` | yes | | Where every output goes |
| `kpi_file` | yes | | The KPI file |
| `as_of` | | today | The date freshness and "not in future" checks are judged against. Set it to the download date to get the same answer whenever the project runs |
| `fiscal_year_start_month` | | 4 | First month of the fiscal year (4 is April, as for the Government of Alberta) |
| `sources` | yes | | The data files, below |
| `facts` | yes | | The star schema, below |
| `impact` | | none | Releases to evaluate, below |
| `feedback` | | none | Free-text comments to group into themes, below |
| `export.formats` | | `[parquet, csv]` | Formats of the Power BI export |
| `seed` | | 42 | Seed for anything random, such as sampling comments |

### Sources

Each entry of `sources` is one table.

| Setting | Default | Meaning |
|---|---|---|
| `name` | | The source's name |
| `path` | | A CSV, TSV, Parquet or Excel file, or a DuckDB or SQLite database |
| `description` | | What the source holds, shown in the quality report |
| `table` | | For a database: the table to read |
| `sheet` | first sheet | For an Excel file: the sheet to read |
| `rename` | | Map of original column name to new name, applied first |
| `types` | | Map of column to `str`, `int`, `float`, `bool`, `date` or `datetime`. Declare every date and number column in a CSV or Excel file, which are read as text otherwise |
| `date_formats` | | Map of column to a `strptime` format for dates stored as text in another layout, such as `"%d/%m/%Y"` |
| `filter` | | A SQL condition; rows that fail it are not loaded |
| `checks` | | Column checks, below |
| `rules` | | Row rules, below |
| `freshness` | | How recent the newest record must be, below |

**Column checks.** `checks` maps a column name to any of:

| Check | Default | Fails a row when |
|---|---|---|
| `nullable` | true | false and the value is missing |
| `unique` | false | true and the value appears more than once |
| `isin` | | the value is not in the list |
| `min`, `max` | | the value is below or above the limit (a number or a date) |
| `regex` | | the value does not match the pattern |
| `not_before` | | the date is before the date in the named column (a request closed before it was made) |
| `not_in_future` | false | true and the date is after `as_of` |
| `tolerance` | 0 | (not a check) the share of rows, from 0 to 1, allowed to fail before the check fails |

A check passes when no row fails, is **within tolerance** (a warning) when the share of failing rows is at most `tolerance`, and fails otherwise. Real administrative data is rarely perfect: a tolerance records that a known defect has been accepted, and the report still counts it.

**Row rules.** Each entry of `rules` is a condition every row should meet, in SQL over the source's columns:

```yaml
rules:
  - name: answered and abandoned within offered
    sql: calls_answered + calls_abandoned <= calls_offered
    description: Answered plus abandoned calls do not exceed calls offered
    tolerance: 0.01
```

A row where the condition cannot be evaluated because a value is missing does not count as failing: completeness is reported separately, for every column.

**Freshness.** `freshness: {date_column: requested_date, max_age_days: 45}` fails the source when its newest date is more than 45 days before `as_of`.

### Facts

Each entry of `facts` becomes a fact table in the star schema. [Data model](data-model.md) shows the demo's.

| Setting | Default | Meaning |
|---|---|---|
| `name` | | The fact's name; the table is `fact_<name>` |
| `source` | | The source it is built from, one row per source row |
| `description`, `grain` | | What it holds and what one row is, for the docs |
| `date` | | The date column that places each row in a period |
| `period` | `day` | The length of time one row covers. A table of quarterly totals dated by quarter start sets `quarter` or `fiscal_quarter`, so the last quarter counts as complete and no KPI asks for a finer frequency |
| `dimensions` | | Map of dimension name to source column. Each becomes a `dim_<name>` table, shared by every fact that uses the same name |
| `measures` | | Map of measure name to a SQL expression over one source row, such as `sample_weight * CASE WHEN source = 'App' THEN 1 ELSE 0 END` |

### Impact

Each entry of `impact` is a release to evaluate. The KPI must be a ratio, such as completed forms over started forms. [Methods](methods.md) explains each method.

| Setting | Default | Meaning |
|---|---|---|
| `name`, `description` | | Shown on the dashboard |
| `kpi` | | The KPI the release was meant to move |
| `release_date` | | The first day everyone had the change |
| `exclude_start`, `exclude_end` | | Days left out of the before and after comparison and the time series, such as an experiment that exposed only part of the traffic |
| `frequency` | `week` | `week` sums days into seven-day bins counted from the release; `day` fits daily values with Newey-West errors |
| `its_window_days` | 91 | Days either side of the release used by the time series model (at least 42; null for every day available) |
| `day_of_week_effects` | true | Weekday terms in the daily model |
| `before_after_days` | 56 | Days either side compared by before and after |
| `alpha` | 0.05 | 1 minus the confidence level |
| `power` | 0.8 | Power for the smallest detectable effect of the A/B test |
| `minimum_detectable_effect` | | Optional: the smallest effect that matters, for the power statement |
| `experiment` | | An A/B test, below |
| `true_effect` | | Synthetic data only: the effect built into the data |
| `simulation` | | Synthetic data only: re-run every method on fresh draws, below |

`experiment` has `arm_column` (a dimension of the KPI's fact), `control` and `treatment` (the arm values), `start` and `end`, and `treatment_share` (default 0.5), the planned share of traffic in the treatment arm, for the sample ratio check. `simulation` has `truth_file` (the `truth.json` that `perf synth` writes), `runs` (default 200, at least 10) and `seed` (default 1000).

### Feedback

| Setting | Default | Meaning |
|---|---|---|
| `source` | | The source holding the comments |
| `text_column`, `date_column` | | The comment and its date |
| `group_column` | | Optional: compare theme shares across this column, such as the version of a form |
| `id_column` | | Optional: identifies each comment; needed only for `truth` |
| `n_themes` | `auto` | How many themes, or `auto` to cut the tree where it has its largest gap |
| `min_themes`, `max_themes` | 3, 10 | The range `auto` chooses from |
| `max_distinct` | 3000 | The most distinct comments clustered; the rest join the theme they are closest to |
| `examples` | 5 | Example comments shown per theme |
| `summarizer` | `none` | `anthropic` to have Claude name and describe each theme. Off by default; see [Data, privacy and governance](data.md) |
| `model` | `claude-opus-5-5` | The Claude model, when `summarizer` is `anthropic` |
| `truth`, `truth_id_column` | | Synthetic data only: a file with the true theme of each comment |

## KPI file

The file holds one list, `kpis`. Every KPI has these settings; the generated [KPI dictionary](kpis.md) shows them for the demo.

| Setting | Required | Meaning |
|---|---|---|
| `id` | yes | Short name used in outputs and links |
| `name`, `group` | yes | Display name, and the group it is shown under |
| `fact` | yes | The fact it is computed from |
| `expression` | one of these two | One aggregate SQL expression over the fact, such as `sum(requests)`, `count(*)` or `median(days_to_close)` |
| `numerator`, `denominator` | | A ratio: each has an `expression`, and optionally its own `fact` and `where`. Both are summed over the period before dividing |
| `where` | | A SQL condition applied before aggregating (to both parts of a ratio on the KPI's fact) |
| `unit` | yes | `count`, `percent` (store shares as 0 to 1), `ratio`, `days`, `hours`, `minutes`, `seconds`, `currency` or `score` |
| `direction` | | `higher_is_better`, `lower_is_better` or `neutral` (default) |
| `frequency` | | `day`, `week`, `month` (default), `quarter`, `year`, `fiscal_quarter` or `fiscal_year` |
| `target` | | The value to meet, in the KPI's unit |
| `target_tolerance` | | How far short of the target counts as "near target" (default 0) |
| `target_note` | | Where the target comes from. Say so when it is illustrative |
| `maturity_days` | | Periods younger than this, counted from the period's end to the last date in the data, are provisional. The share of requests closed within 30 days cannot be known until 30 days have passed |
| `dimensions` | | The breakdowns offered in the dashboard's drill-down |
| `decimals` | | Decimal places shown (default by unit) |
| `logic_model` | | `input`, `activity`, `output` (default) or `outcome` |
| `definition`, `formula`, `plain_language` | yes | What it measures, precisely and in everyday words |
| `data_source`, `owner` | yes | Where the data comes from and who answers for the KPI |
| `reporting` | | How often and where it is reported |

Expressions may use the fact's measures, its dimensions and the date attributes of `dim_date` (such as `year`, `month`, `day_of_week` and `fiscal_year`).

**Status against target.** With `higher_is_better`, a value at or above the target has **met** it; within `target_tolerance` below, it is **near**; further below, **not met**. `lower_is_better` is the mirror image. A `neutral` KPI with a target has met it when it is within the tolerance either side. Without a target the status is **no target**.
