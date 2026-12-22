# KPI dictionary

<!-- Written by `perf docs --config configs/demo.yaml`. Edit the YAML, not this page. -->

Every KPI below is defined once, in `kpis.yaml`. The same definitions compute the numbers, build the dashboard and write this page. To change one, edit the file and run `perf docs --config configs/demo.yaml` again.

## Logic model

A logic model reads from what a service spends to what changes for the people it serves. Each KPI sits at one stage.

| Stage | What it covers | KPIs |
|---|---|---|
| Inputs | What the service spends: staff, money, systems. | ePermit cost per completed renewal |
| Activities | What the service does with them. | ePermit form errors per start |
| Outputs | What it delivers: requests handled, calls answered, sessions. | 311 service requests; Calls offered to 311; alis.alberta.ca sessions; Pages viewed per alis.alberta.ca session; ePermit sessions |
| Outcomes | What changes for the people served: speed, success, satisfaction. | 311 requests closed within 30 days; Median days to close a 311 request; Share of 311 requests made in the app; Share of calls answered; Share of calls abandoned; Average speed of answer; Share of alis.alberta.ca sessions from Alberta; ePermit completion rate; Median minutes to complete an ePermit renewal; ePermit satisfaction score |

## At a glance

| KPI | Group | Stage | Better when | Target | Reported |
|---|---|---|---|---|---|
| 311 service requests | 311 service requests | output | neither |  | monthly |
| 311 requests closed within 30 days | 311 service requests | outcome | higher | 90.0% | monthly |
| Median days to close a 311 request | 311 service requests | outcome | lower | 3.0 days | monthly |
| Share of 311 requests made in the app | 311 service requests | outcome | higher | 25.0% | monthly |
| Calls offered to 311 | 311 contact centre | output | neither |  | monthly |
| Share of calls answered | 311 contact centre | outcome | higher | 90.0% | monthly |
| Share of calls abandoned | 311 contact centre | outcome | lower | 5.0% | monthly |
| Average speed of answer | 311 contact centre | outcome | lower | 60 seconds | monthly |
| alis.alberta.ca sessions | alis.alberta.ca website | output | neither |  | by fiscal quarter |
| Share of alis.alberta.ca sessions from Alberta | alis.alberta.ca website | outcome | neither |  | by fiscal quarter |
| Pages viewed per alis.alberta.ca session | alis.alberta.ca website | output | neither |  | by fiscal quarter |
| ePermit sessions | ePermit renewal (synthetic) | output | neither |  | monthly |
| ePermit completion rate | ePermit renewal (synthetic) | outcome | higher | 65.0% | monthly |
| ePermit form errors per start | ePermit renewal (synthetic) | activity | lower | 0.30 | monthly |
| Median minutes to complete an ePermit renewal | ePermit renewal (synthetic) | outcome | lower | 5.0 minutes | monthly |
| ePermit satisfaction score | ePermit renewal (synthetic) | outcome | higher | 4.00 | monthly |
| ePermit cost per completed renewal | ePermit renewal (synthetic) | input | lower | $8.00 | monthly |

## 311 service requests

### 311 service requests

*How many times residents asked the City to fix, check or explain something through 311.*

- **ID:** `requests_311`
- **Definition:** Service requests made to Calgary 311 in the period, by any channel, including duplicates.
- **Formula:** count of service requests by requested date
- **Computed as:** `sum(requests)` over `requests_311`
- **Unit:** count
- **Better when:** neither
- **Target:** none
- **Logic model stage:** output
- **Period:** monthly
- **Breakdowns:** channel, agency, service, community
- **Data source:** City of Calgary, 311 Service Requests (data.calgary.ca, iahh-g8bj)
- **Owner:** 311 service owner
- **Reporting:** Monthly; quarterly in the performance report

### 311 requests closed within 30 days

*Of the problems residents reported, how many the City resolved within a month.*

- **ID:** `requests_closed_30d`
- **Definition:** Share of non-duplicate requests opened in the period that were closed within 30 days of being opened. Requests still open count as not closed.
- **Formula:** requests closed within 30 days / requests opened (duplicates excluded)
- **Computed as:** numerator `sum(closed_within_30_days)` over `requests_311`; denominator `sum(requests)` over `requests_311` (both, where `duplicates = 0`)
- **Unit:** percent
- **Better when:** higher
- **Target:** 90.0% (near target within 2.0 points)
- **Target note:** Illustrative service standard, not an official City target.
- **Logic model stage:** outcome
- **Period:** monthly
- **Provisional:** until 30 days after a period ends
- **Breakdowns:** agency, service, channel
- **Data source:** City of Calgary, 311 Service Requests (data.calgary.ca, iahh-g8bj)
- **Owner:** 311 service owner
- **Reporting:** Monthly, once a month has had 30 days to close

### Median days to close a 311 request

*How long a typical request takes to be resolved; half take less time and half take more.*

- **ID:** `median_days_to_close`
- **Definition:** Median number of days from request to closure, for non-duplicate requests opened in the period that have closed.
- **Formula:** median(closed date - requested date), closed requests only
- **Computed as:** `median(days_to_close)` over `requests_311`, where `duplicates = 0 AND days_to_close IS NOT NULL`
- **Unit:** days
- **Better when:** lower
- **Target:** 3.0 days (near target within 0.5 days)
- **Target note:** Illustrative service standard, not an official City target.
- **Logic model stage:** outcome
- **Period:** monthly
- **Provisional:** until 60 days after a period ends
- **Breakdowns:** agency, service
- **Data source:** City of Calgary, 311 Service Requests (data.calgary.ca, iahh-g8bj)
- **Owner:** 311 service owner
- **Reporting:** Monthly, once a month has had 60 days, so slow cases are counted

### Share of 311 requests made in the app

*How many residents chose the self-service app over calling or other channels.*

- **ID:** `app_share`
- **Definition:** Share of all 311 requests in the period whose source is the 311 mobile app.
- **Formula:** requests with source App / all requests
- **Computed as:** numerator `sum(app_requests)` over `requests_311`; denominator `sum(requests)` over `requests_311`
- **Unit:** percent
- **Better when:** higher
- **Target:** 25.0% (near target within 2.0 points)
- **Target note:** Illustrative digital channel goal, not an official City target.
- **Logic model stage:** outcome
- **Period:** monthly
- **Breakdowns:** agency, service
- **Data source:** City of Calgary, 311 Service Requests (data.calgary.ca, iahh-g8bj)
- **Owner:** Digital channel lead
- **Reporting:** Monthly

## 311 contact centre

### Calls offered to 311

*How many people phoned the City for help.*

- **ID:** `calls_offered`
- **Definition:** Inbound calls that reached the 311 line or the City general line (403-268-CITY) in the period. Outbound callbacks are excluded.
- **Formula:** sum of calls offered, inbound queues
- **Computed as:** `sum(offered)` over `calls_311`, where `direction = 'inbound'`
- **Unit:** count
- **Better when:** neither
- **Target:** none
- **Logic model stage:** output
- **Period:** monthly
- **Breakdowns:** queue
- **Data source:** City of Calgary, 311 Call Center Daily Statistics (data.calgary.ca, rz7i-fryz)
- **Owner:** Contact centre manager
- **Reporting:** Monthly; daily for staffing

### Share of calls answered

*Of the people who phoned, how many got through to a person.*

- **ID:** `answer_rate`
- **Definition:** Inbound calls answered by an agent as a share of inbound calls offered.
- **Formula:** calls answered / calls offered, inbound queues
- **Computed as:** numerator `sum(answered)` over `calls_311`; denominator `sum(offered)` over `calls_311` (both, where `direction = 'inbound'`)
- **Unit:** percent
- **Better when:** higher
- **Target:** 90.0% (near target within 2.0 points)
- **Target note:** Illustrative service standard, not an official City target.
- **Logic model stage:** outcome
- **Period:** monthly
- **Breakdowns:** queue
- **Data source:** City of Calgary, 311 Call Center Daily Statistics (data.calgary.ca, rz7i-fryz)
- **Owner:** Contact centre manager
- **Reporting:** Monthly; daily for staffing

### Share of calls abandoned

*How many callers gave up before anyone answered.*

- **ID:** `abandon_rate`
- **Definition:** Inbound calls where the caller hung up while waiting, as a share of inbound calls offered.
- **Formula:** calls abandoned / calls offered, inbound queues
- **Computed as:** numerator `sum(abandoned)` over `calls_311`; denominator `sum(offered)` over `calls_311` (both, where `direction = 'inbound'`)
- **Unit:** percent
- **Better when:** lower
- **Target:** 5.0% (near target within 1.0 points)
- **Target note:** Illustrative service standard, not an official City target.
- **Logic model stage:** outcome
- **Period:** monthly
- **Breakdowns:** queue
- **Data source:** City of Calgary, 311 Call Center Daily Statistics (data.calgary.ca, rz7i-fryz)
- **Owner:** Contact centre manager
- **Reporting:** Monthly; daily for staffing

### Average speed of answer

*How long a caller who got through typically waited.*

- **ID:** `average_speed_of_answer`
- **Definition:** Average time an answered inbound caller waited before an agent picked up.
- **Formula:** total answer delay / calls answered, inbound queues
- **Computed as:** numerator `sum(answer_wait_seconds)` over `calls_311`; denominator `sum(answered)` over `calls_311` (both, where `direction = 'inbound'`)
- **Unit:** seconds
- **Better when:** lower
- **Target:** 60 seconds (near target within 10 seconds)
- **Target note:** Illustrative service standard, not an official City target.
- **Logic model stage:** outcome
- **Period:** monthly
- **Breakdowns:** queue
- **Data source:** City of Calgary, 311 Call Center Daily Statistics (data.calgary.ca, rz7i-fryz)
- **Owner:** Contact centre manager
- **Reporting:** Monthly; daily for staffing

## alis.alberta.ca website

### alis.alberta.ca sessions

*How many visits the province's career information site received.*

- **ID:** `alis_sessions`
- **Definition:** Web sessions on alis.alberta.ca, the Government of Alberta career, learning and employment site, in the fiscal quarter.
- **Formula:** sum of sessions
- **Computed as:** `sum(sessions)` over `alis_traffic`
- **Unit:** count
- **Better when:** neither
- **Target:** none
- **Logic model stage:** output
- **Period:** by fiscal quarter (the fiscal year starts in April)
- **Data source:** Government of Alberta, alis.alberta.ca Web Traffic (open.alberta.ca)
- **Owner:** Digital channel lead
- **Reporting:** Quarterly, as published

### Share of alis.alberta.ca sessions from Alberta

*How much of the site's traffic comes from the Albertans it is built for.*

- **ID:** `alis_alberta_share`
- **Definition:** Sessions located in Calgary, Edmonton or the rest of Alberta, as a share of all sessions.
- **Formula:** (Calgary + Edmonton + rest of Alberta sessions) / sessions
- **Computed as:** numerator `sum(alberta_sessions)` over `alis_traffic`; denominator `sum(sessions)` over `alis_traffic`
- **Unit:** percent
- **Better when:** neither
- **Target:** none
- **Logic model stage:** outcome
- **Period:** by fiscal quarter (the fiscal year starts in April)
- **Data source:** Government of Alberta, alis.alberta.ca Web Traffic (open.alberta.ca)
- **Owner:** Digital channel lead
- **Reporting:** Quarterly, as published

### Pages viewed per alis.alberta.ca session

*How many pages a typical visitor looks at.*

- **ID:** `alis_pages_per_session`
- **Definition:** Page views divided by sessions.
- **Formula:** page views / sessions
- **Computed as:** numerator `sum(pageviews)` over `alis_traffic`; denominator `sum(sessions)` over `alis_traffic`
- **Unit:** ratio
- **Better when:** neither
- **Target:** none
- **Logic model stage:** output
- **Period:** by fiscal quarter (the fiscal year starts in April)
- **Data source:** Government of Alberta, alis.alberta.ca Web Traffic (open.alberta.ca)
- **Owner:** Digital channel lead
- **Reporting:** Quarterly, as published

## ePermit renewal (synthetic)

### ePermit sessions

*How many visits the online service received.*

- **ID:** `epermit_sessions`
- **Definition:** Visits to the online renewal service.
- **Formula:** count of sessions
- **Computed as:** `count(*)` over `epermit_sessions`
- **Unit:** count
- **Better when:** neither
- **Target:** none
- **Logic model stage:** output
- **Period:** monthly
- **Breakdowns:** device, traffic_source
- **Data source:** Synthetic event log (perf synth), fictional service
- **Owner:** Product owner, ePermit
- **Reporting:** Monthly; daily after a release

### ePermit completion rate

*Of the people who began the online form, how many finished it.*

- **ID:** `epermit_completion_rate`
- **Definition:** Sessions that submitted the renewal form, as a share of sessions that started it.
- **Formula:** forms submitted / forms started
- **Computed as:** numerator `sum(completed)` over `epermit_sessions`; denominator `sum(started)` over `epermit_sessions`
- **Unit:** percent
- **Better when:** higher
- **Target:** 65.0% (near target within 2.0 points)
- **Target note:** Illustrative target for a fictional service.
- **Logic model stage:** outcome
- **Period:** monthly
- **Breakdowns:** device, traffic_source, user_type, version
- **Data source:** Synthetic event log (perf synth), fictional service
- **Owner:** Product owner, ePermit
- **Reporting:** Monthly; daily after a release

### ePermit form errors per start

*How often the form stopped people with an error message.*

- **ID:** `epermit_errors_per_start`
- **Definition:** Validation errors shown to users, per form started.
- **Formula:** errors shown / forms started
- **Computed as:** numerator `sum(errors)` over `epermit_sessions`; denominator `sum(started)` over `epermit_sessions`
- **Unit:** ratio
- **Better when:** lower
- **Target:** 0.30 (near target within 0.03)
- **Target note:** Illustrative target for a fictional service.
- **Logic model stage:** activity
- **Period:** monthly
- **Breakdowns:** device, version
- **Data source:** Synthetic event log (perf synth), fictional service
- **Owner:** Product owner, ePermit
- **Reporting:** Monthly; daily after a release

### Median minutes to complete an ePermit renewal

*How much of a person's time a typical renewal takes.*

- **ID:** `epermit_minutes_to_complete`
- **Definition:** Median session length, in minutes, of sessions that submitted the form.
- **Formula:** median(session duration) for completed sessions / 60
- **Computed as:** `median(duration_seconds) / 60` over `epermit_sessions`, where `completed = 1`
- **Unit:** minutes
- **Better when:** lower
- **Target:** 5.0 minutes (near target within 0.5 minutes)
- **Target note:** Illustrative target for a fictional service.
- **Logic model stage:** outcome
- **Period:** monthly
- **Breakdowns:** device
- **Data source:** Synthetic event log (perf synth), fictional service
- **Owner:** Product owner, ePermit
- **Reporting:** Monthly

### ePermit satisfaction score

*How satisfied the people who answered the exit survey were, out of 5.*

- **ID:** `epermit_satisfaction`
- **Definition:** Mean rating, from 1 (very dissatisfied) to 5 (very satisfied), on the exit survey.
- **Formula:** mean of satisfaction ratings
- **Computed as:** `avg(satisfaction)` over `epermit_survey`
- **Unit:** score
- **Better when:** higher
- **Target:** 4.00 (near target within 0.10)
- **Target note:** Illustrative target for a fictional service.
- **Logic model stage:** outcome
- **Period:** monthly
- **Breakdowns:** version
- **Data source:** Synthetic exit survey (perf synth), fictional service
- **Owner:** Product owner, ePermit
- **Reporting:** Monthly

### ePermit cost per completed renewal

*What each finished online renewal costs to deliver.*

- **ID:** `epermit_cost_per_completion`
- **Definition:** Monthly operating cost of the service divided by renewals completed online in the month.
- **Formula:** operating cost / forms submitted
- **Computed as:** numerator `sum(operating_cost)` over `epermit_costs`; denominator `sum(completed)` over `epermit_sessions`
- **Unit:** currency
- **Better when:** lower
- **Target:** $8.00 (near target within $0.50)
- **Target note:** Illustrative target for a fictional service.
- **Logic model stage:** input
- **Period:** monthly
- **Data source:** Synthetic cost and event data (perf synth), fictional service
- **Owner:** Finance business partner
- **Reporting:** Monthly
