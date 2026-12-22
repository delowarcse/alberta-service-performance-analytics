# Data model

<!-- Written by `perf docs --config configs/demo.yaml`. Edit the YAML, not this page. -->

`perf ingest` loads each source into DuckDB and builds a star schema from the `facts` section of the config: one fact table per fact, one dimension table per dimension, and a shared date dimension. The same tables are exported as CSV and Parquet for Power BI (see [Power BI](powerbi.md)).

## Tables

| Table | One row per | Built from |
|---|---|---|
| fact_requests_311 | service request | `requests_311` |
| fact_calls_311 | queue and day | `calls_311` |
| fact_alis_traffic | fiscal quarter | `alis_traffic` |
| fact_epermit_sessions | session | `epermit_sessions` |
| fact_epermit_survey | survey response | `epermit_survey` |
| fact_epermit_costs | month | `epermit_costs` |
| dim_date | day | every date the facts cover |
| dim_agency | agency | values in `fact_requests_311` |
| dim_arm | arm | values in `fact_epermit_sessions` |
| dim_channel | channel | values in `fact_requests_311` |
| dim_community | community | values in `fact_requests_311` |
| dim_device | device | values in `fact_epermit_sessions` |
| dim_direction | direction | values in `fact_calls_311` |
| dim_queue | queue | values in `fact_calls_311` |
| dim_service | service | values in `fact_requests_311` |
| dim_traffic_source | traffic source | values in `fact_epermit_sessions` |
| dim_user_type | user type | values in `fact_epermit_sessions` |
| dim_version | version | values in `fact_epermit_sessions`, `fact_epermit_survey` |

Every fact table has a `date_key` (the date as YYYYMMDD) that joins to `dim_date`, and one `<dimension>_key` per dimension that joins to `dim_<dimension>`. A dimension used by more than one fact is shared by them (a conformed dimension), so one slicer filters both. A missing value becomes the member `(not recorded)`, so no fact row drops out of a join. `dim_date` carries year, quarter, month, ISO week, day of week, weekend flag, and the fiscal year and quarter (the fiscal year starts in April).

## fact_requests_311

One row per 311 service request. Built from source `requests_311`, dated by `requested_date`.

**Dimensions**

| Dimension | Source column |
|---|---|
| channel | `source` |
| agency | `agency_responsible` |
| service | `service_name` |
| community | `comm_name` |

**Measures**

| Measure | SQL over each source row |
|---|---|
| requests | `sample_weight` |
| duplicates | `sample_weight * CASE WHEN status_description LIKE 'Duplicate%' THEN 1 ELSE 0 END` |
| closed_within_30_days | `sample_weight * CASE WHEN closed_date IS NOT NULL AND date_diff('day', requested_date, closed_date) <= 30 THEN 1 ELSE 0 END` |
| days_to_close | `date_diff('day', requested_date, closed_date)` |
| app_requests | `sample_weight * CASE WHEN source = 'App' THEN 1 ELSE 0 END` |

## fact_calls_311

One row per contact centre queue per day. Built from source `calls_311`, dated by `call_date`.

**Dimensions**

| Dimension | Source column |
|---|---|
| queue | `queue` |
| direction | `direction` |

**Measures**

| Measure | SQL over each source row |
|---|---|
| offered | `calls_offered` |
| answered | `calls_answered` |
| abandoned | `calls_abandoned` |
| answer_wait_seconds | `answer_delay_total_seconds` |

## fact_alis_traffic

One row per fiscal quarter of alis.alberta.ca traffic. Built from source `alis_traffic`, dated by `quarter_start`.

**Measures**

| Measure | SQL over each source row |
|---|---|
| sessions | `sessions` |
| pageviews | `pageviews` |
| alberta_sessions | `sessions_calgary + sessions_edmonton + sessions_rest_of_alberta` |
| international_sessions | `sessions_international` |

## fact_epermit_sessions

One row per session on the ePermit service. Built from source `epermit_sessions`, dated by `session_date`.

**Dimensions**

| Dimension | Source column |
|---|---|
| device | `device` |
| traffic_source | `channel` |
| user_type | `user_type` |
| version | `version` |
| arm | `experiment_arm` |

**Measures**

| Measure | SQL over each source row |
|---|---|
| started | `CAST(form_started AS INTEGER)` |
| completed | `CAST(form_completed AS INTEGER)` |
| errors | `error_count` |
| duration_seconds | `duration_seconds` |

## fact_epermit_survey

One row per exit survey response. Built from source `epermit_survey`, dated by `response_date`.

**Dimensions**

| Dimension | Source column |
|---|---|
| version | `version` |

**Measures**

| Measure | SQL over each source row |
|---|---|
| satisfaction | `satisfaction` |

## fact_epermit_costs

One row per month of operating cost. Built from source `epermit_costs`, dated by `month`.

**Measures**

| Measure | SQL over each source row |
|---|---|
| operating_cost | `operating_cost` |
