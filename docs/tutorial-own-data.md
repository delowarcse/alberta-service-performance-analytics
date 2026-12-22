# Use your own data

This tutorial measures a service from one data file in about ten minutes. It uses the Calgary 311 contact centre statistics bundled with the repository as the example, so every output shown here is what you will see. Substitute your own CSV, TSV, Parquet or Excel file: the steps are the same.

## 1. Start a project from the file

```bash
mkdir my-project
cp data/sample/calgary_311_calls.parquet my-project/
cd my-project
perf init --data calgary_311_calls.parquet
```

```text
wrote project.yaml
wrote kpis.yaml
Next: edit them, then run: perf run --config project.yaml
```

`perf init` reads the file and guesses a starting config: the type of every column, a fact table dated by the first date column, text columns with a few distinct values as dimensions, number columns as measures, a check that dates are present and not in the future, and the allowed values of each dimension. It also writes one KPI, the monthly volume, so there is something to compute at once. Without `--data` it writes a fuller, commented template with five common KPIs (volume, completion rate, wait time, satisfaction and cost per transaction) to learn from.

## 2. Check what it guessed

Open `project.yaml`. The parts that matter most:

```yaml
sources:
- name: calgary_311_calls
  path: calgary_311_calls.parquet
  types:
    call_date: date
    calls_offered: int
    calls_answered: int
    ...
  checks:
    call_date:
      nullable: false
      not_in_future: true
    direction:
      isin:
      - inbound
      - outbound
facts:
- name: calgary_311_calls
  source: calgary_311_calls
  date: call_date
  dimensions:
    queue: queue
    direction: direction
    ...
  measures:
    records: '1'
    calls_offered: '"calls_offered"'
    calls_answered: '"calls_answered"'
    ...
```

The guesses reflect the file as it was when `perf init` read it. Tighten them to what the data should be: an `isin` list made from today's values will fail when a new queue appears, which may be what you want, or not. [Configuration](configuration.md) lists every setting.

## 3. Define a KPI that matters

The volume KPI counts rows. Add the share of calls answered to `kpis.yaml`:

```yaml
- id: answer_rate
  name: Share of calls answered
  group: Calgary 311 calls
  fact: calgary_311_calls
  numerator: {expression: sum(calls_answered)}
  denominator: {expression: sum(calls_offered)}
  where: direction = 'inbound'
  unit: percent
  direction: higher_is_better
  frequency: month
  target: 0.90
  target_tolerance: 0.02
  target_note: Illustrative standard for the tutorial.
  dimensions: [queue]
  logic_model: outcome
  definition: Inbound calls answered by an agent as a share of inbound calls offered.
  formula: calls answered / calls offered, inbound queues
  plain_language: Of the people who phoned, how many got through to a person.
  data_source: City of Calgary, 311 Call Center Daily Statistics
  owner: Contact centre manager
```

A ratio KPI sums its numerator and denominator over each period before dividing, so a busy day counts for more than a quiet one. `where` keeps outbound callbacks out of both. With a target of 90% and a tolerance of 2 points, a month at 88% or above but under 90% is "near target", and below 88% "not met".

## 4. Run it

```bash
perf run --config project.yaml
```

```text
[1/5] ingest
  loaded calgary_311_calls: 1,376 of 1,376 rows
  fact_calgary_311_calls: 1,376 rows
  exported 11 files to ...\my-project\outputs\export
  done in 0.3 s
[2/5] validate
  pass: 5 checks passed, 0 within tolerance, 0 failed
  done in 0.2 s
[3/5] kpis
  Volume                        November 2026             110  no target
  Share of calls answered       November 2026           93.1%  met
  done in 0.4 s
[4/5] impact
  no impact section in the config
  done in 0.0 s
[5/5] feedback
  no feedback section in the config
  done in 0.0 s
Finished in 0.9 s. Outputs: ...\my-project\outputs
Open the dashboard with: perf dashboard --config project.yaml
```

The latest month reported is November 2026, not December: the file ends on December 20, and a month is only reported once it is complete.

## 5. Look at it

```bash
perf dashboard --config project.yaml
perf docs --config project.yaml       # writes outputs/kpis.md and outputs/data-model.md
```

## When something is wrong

Errors name the file, the entry and what to change. A misspelt setting:

```text
error: KPI file ...\kpis.yaml has 1 problem(s):
  - kpis[answer_rate].wher: unknown setting (check the spelling)
```

A column the fact does not have:

```text
error: KPI 'answer_rate': the SQL for fact 'calgary_311_calls' failed: Binder Error: Referenced column "calls_answerd" not found in FROM clause!
Candidate bindings: "calls_answered", "calls_offered", "calls_abandoned", "fiscal_year", "answer_delay_max_seconds"
...
KPI expressions may use the fact's measures, dimensions and date attributes.
```

## Going further

- **More checks.** Add `rules` (a SQL condition every row should meet) and `freshness` (how old the newest record may be) to each source. A `tolerance` turns a known, accepted defect into a warning instead of a failure.
- **Text dates and other layouts.** CSV and Excel columns are read as text unless `types` says otherwise; `date_formats` reads dates such as `22/12/2026`, `rename` maps awkward column names, `sheet` picks an Excel sheet, and `table` reads from a DuckDB or SQLite database.
- **A release to evaluate.** Add an `impact` section with the KPI and the release date, and an `experiment` if part of the traffic saw the change first. See [Methods](methods.md).
- **Comments to group.** Add a `feedback` section naming the text column. Everything runs offline.
- **Several services.** One project can hold many sources and facts, and one KPI file can define KPIs across all of them, as the demo does.
