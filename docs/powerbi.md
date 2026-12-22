# Power BI

`perf ingest` exports the star schema to `<output_dir>/export/` as Parquet and CSV: one file per fact and dimension table, and `schema.json` listing every table, column, type, row count and relationship. Power BI reads these directly, so a Power BI report and the dashboard can share one set of definitions.

## Load the tables

1. In Power BI Desktop, choose **Get data**, then **Parquet**, and load each file in `outputs/demo/export/` (or use **Folder** and expand the Parquet files). Parquet keeps the column types; the CSV files hold the same data for tools that need text.
2. In the model view, create the relationships listed in `schema.json`: every `fact_*[date_key]` to `dim_date[date_key]`, and every `fact_*[<dimension>_key]` to `dim_<dimension>[<dimension>_key]`. All are many to one, filtering from the dimension to the fact. Because each key has the same name in both tables, Power BI's relationship detection usually finds them.
3. Mark `dim_date` as the date table, on `dim_date[date]`. It has one row for every day from the first to the last date in the facts. DAX time intelligence expects whole years, so extend it (or build a calendar with `CALENDAR`) before using functions such as `SAMEPERIODLASTYEAR` near the ends of the data.
4. Hide the key columns, and sort `dim_date[month_name]` by `dim_date[month]`.

[Data model](data-model.md) describes every table.

## Measures

Each measure below mirrors one KPI in the [KPI dictionary](kpis.md). A ratio divides two sums, exactly as the KPI does; it never averages rates. `scripts/check_powerbi.py` computes each of these from the exported files alone, joining through the keys as these relationships do, and compares every reportable period with the tool's own `kpi_values.parquet`. On the demo and the full data, all 17 KPIs match exactly:

```bash
python scripts/check_powerbi.py outputs/demo
...
largest difference across all KPIs: 0.00e+00
```

### 311 service requests

```dax
Requests = SUM ( fact_requests_311[requests] )

Closed within 30 days % =
DIVIDE (
    CALCULATE ( SUM ( fact_requests_311[closed_within_30_days] ), fact_requests_311[duplicates] = 0 ),
    CALCULATE ( SUM ( fact_requests_311[requests] ), fact_requests_311[duplicates] = 0 )
)

Median days to close =
CALCULATE (
    MEDIAN ( fact_requests_311[days_to_close] ),
    fact_requests_311[duplicates] = 0,
    NOT ISBLANK ( fact_requests_311[days_to_close] )
)

App share % =
DIVIDE ( SUM ( fact_requests_311[app_requests] ), SUM ( fact_requests_311[requests] ) )
```

In the demo, each request stands for 20 (`sample_weight`), so `Requests` estimates the real total. The median needs no weight because every sampled request has the same one.

### 311 contact centre

```dax
Calls offered =
CALCULATE ( SUM ( fact_calls_311[offered] ), dim_direction[direction] = "inbound" )

Share of calls answered % =
CALCULATE (
    DIVIDE ( SUM ( fact_calls_311[answered] ), SUM ( fact_calls_311[offered] ) ),
    dim_direction[direction] = "inbound"
)

Share of calls abandoned % =
CALCULATE (
    DIVIDE ( SUM ( fact_calls_311[abandoned] ), SUM ( fact_calls_311[offered] ) ),
    dim_direction[direction] = "inbound"
)

Average speed of answer (s) =
CALCULATE (
    DIVIDE ( SUM ( fact_calls_311[answer_wait_seconds] ), SUM ( fact_calls_311[answered] ) ),
    dim_direction[direction] = "inbound"
)
```

### alis.alberta.ca

```dax
alis sessions = SUM ( fact_alis_traffic[sessions] )

alis share from Alberta % =
DIVIDE ( SUM ( fact_alis_traffic[alberta_sessions] ), SUM ( fact_alis_traffic[sessions] ) )

alis pages per session =
DIVIDE ( SUM ( fact_alis_traffic[pageviews] ), SUM ( fact_alis_traffic[sessions] ) )
```

The source is quarterly. Put `dim_date[fiscal_year]` and `dim_date[fiscal_quarter]` on the axis, not months.

### ePermit renewal (synthetic)

```dax
ePermit sessions = COUNTROWS ( fact_epermit_sessions )

ePermit completion rate % =
DIVIDE ( SUM ( fact_epermit_sessions[completed] ), SUM ( fact_epermit_sessions[started] ) )

ePermit errors per start =
DIVIDE ( SUM ( fact_epermit_sessions[errors] ), SUM ( fact_epermit_sessions[started] ) )

ePermit median minutes to complete =
CALCULATE ( MEDIAN ( fact_epermit_sessions[duration_seconds] ), fact_epermit_sessions[completed] = 1 ) / 60

ePermit satisfaction = AVERAGE ( fact_epermit_survey[satisfaction] )

ePermit cost per completed renewal =
DIVIDE ( SUM ( fact_epermit_costs[operating_cost] ), SUM ( fact_epermit_sessions[completed] ) )
```

Cost per completed renewal joins two facts through `dim_date`, so slice it by date only: costs are not recorded by device or channel.

## Targets and status

A status measure for a KPI where higher is better, with the target and tolerance from the KPI file:

```dax
Closed within 30 days status =
VAR v = [Closed within 30 days %]
VAR target = 0.90
VAR tolerance = 0.02
RETURN
    SWITCH (
        TRUE (),
        ISBLANK ( v ), BLANK (),
        v >= target, "Met",
        v >= target - tolerance, "Near target",
        "Not met"
    )
```

For a KPI where lower is better, compare `v <= target` and `v <= target + tolerance`.

## Provisional periods

DAX cannot tell that last month's share closed within 30 days is still rising as requests close. The tool marks every period as complete, mature and reportable in `<output_dir>/kpi_values.parquet`. For official reporting, load that file as a table and report from its `value` where `reportable` is true; use the measures above for exploring and slicing.
