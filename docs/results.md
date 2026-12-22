# Results

Every number on this page comes from running the code on the complete open data, downloaded on December 22, 2026:

```bash
perf download
perf synth
perf run --config configs/full.yaml
python scripts/findings.py outputs/full
```

The last command prints each figure quoted below. The 311 and alis.alberta.ca data are real; the ePermit service is synthetic, and its results check the methods rather than describe a real service. The targets are illustrative.

## Status at a glance

The latest reportable period of each KPI. Of the 11 KPIs with a target, 8 met it, 2 were near it and 1 missed it.

| KPI | Period | Value | Status | Change on the period before | Change on a year before |
|---|---|---|---|---|---|
| 311 service requests | Nov 2026 | 37,489 | no target | +0.4% | +13.4% |
| 311 requests closed within 30 days | Oct 2026 | 89.4% | near target (90%) | +2.1 points | -0.8 points |
| Median days to close a 311 request | Sep 2026 | 2.0 days | met (3 days) | -1.0 day | -1.0 day |
| Share of 311 requests made in the app | Nov 2026 | 16.7% | not met (25%) | +1.2 points | +0.1 points |
| Calls offered to 311 | Nov 2026 | 38,164 | no target | -5.3% | |
| Share of calls answered | Nov 2026 | 93.1% | met (90%) | -1.5 points | |
| Share of calls abandoned | Nov 2026 | 3.8% | met (5%) | +1.0 points | |
| Average speed of answer | Nov 2026 | 41 seconds | met (60 s) | +10 s | |
| alis.alberta.ca sessions | Q2 2026-27 | 907,512 | no target | -12.2% | -4.2% |
| Share of alis.alberta.ca sessions from Alberta | Q2 2026-27 | 43.5% | no target | +3.5 points | -18.3 points |
| Pages viewed per alis.alberta.ca session | Q2 2026-27 | 3.95 | no target | +0.47 | +0.25 |
| ePermit sessions (synthetic) | Jun 2026 | 18,762 | no target | -5.0% | +11.8% |
| ePermit completion rate (synthetic) | Jun 2026 | 69.0% | met (65%) | +0.6 points | +6.6 points |
| ePermit form errors per start (synthetic) | Jun 2026 | 0.28 | met (0.30) | -0.02 | -0.14 |
| Median minutes to complete an ePermit renewal (synthetic) | Jun 2026 | 4.5 minutes | met (5) | +0.1 | +0.1 |
| ePermit satisfaction score (synthetic) | Jun 2026 | 3.93 | near target (4.0) | -0.02 | +0.32 |
| ePermit cost per completed renewal (synthetic) | Jun 2026 | $6.88 | met ($8.00) | +$0.16 | -$1.51 |

The contact centre file starts in November 2025, so it has no year-earlier comparison yet.

## What the real data shows

**The 311 contact centre fell behind in summer 2026, then recovered.** Inbound calls rose from 44,190 in April to 64,536 in June. The share answered fell from 97.9% in April to 83.5% in July, below the illustrative 90% standard from May to July, and the average wait before an answer rose from 15 to 94 seconds. By September the answer rate was back to 95.5%.

| Month | Calls offered | Answered | Abandoned | Speed of answer |
|---|---|---|---|---|
| Apr 2026 | 44,190 | 97.9% | 1.4% | 15 s |
| May 2026 | 55,715 | 86.9% | 6.1% | 73 s |
| Jun 2026 | 64,536 | 89.2% | 5.0% | 63 s |
| Jul 2026 | 56,103 | 83.5% | 7.0% | 94 s |
| Aug 2026 | 49,340 | 93.6% | 3.5% | 38 s |
| Sep 2026 | 43,937 | 95.5% | 2.6% | 29 s |

A year of data cannot say whether this is a yearly pattern or a one-off; the dashboard will start to tell once a second summer arrives.

**Fewer 311 requests are closed within 30 days than in 2023.** 90.0% of the 546,139 non-duplicate requests made in 2023 were closed within 30 days, against 87.9% in 2024, 87.8% in 2025 and 88.1% from January to October 2026. After allowing for the season (lowest in August, highest in December), the rate has been falling by about 0.4 points a year. The typical request is closed faster, though: the median fell to 2.0 days in September 2026, and has been falling by about 12.7% a year. The typical case is getting quicker while the share left open beyond 30 days has grown, from 10.0% to about 12%.

**Request volumes are seasonal and edging down.** 311 requests peak in June and are lowest in February. After allowing for that, they have fallen by about 3.8% a year since January 2023, although November 2026 (37,489) was 13.4% above November 2025.

**Self-service has stalled.** 16.7% of requests came through the app in November 2026, against an illustrative goal of 25%. There is no clear trend since January 2023; app use peaks in July and is lowest in January. September 2024 (23.9%) stood out as unusually high.

**alis.alberta.ca now reaches more people outside Alberta than in it.** In 2015-16, 75.2% of sessions on the province's career site came from Alberta and 9.3% from outside Canada. In the first half of 2026-27, 41.7% came from Alberta and 47.0% from outside Canada. Sessions peaked at 4,976,666 in 2022-23, when visitors also viewed the fewest pages per session (2.73); pages per session have since recovered to 3.90 in 2025-26. Whether the international traffic is newcomers planning a move, students, or automated visitors, the published data cannot say, and it is the first thing to check before reading these KPIs as a change in Albertans' use.

## What the checks found in the data

**A channel was recoded in 2024.** Requests recorded as made by phone fell from 10,243 in April 2024 to none from October 2024, while "Other" rose by about as much: phone and other together moved smoothly (37,425 in April, 37,939 in May). That points to a change in how requests were coded, not in how residents contacted the City, and it means a phone-share KPI built on this field would show a collapse that never happened. The app share is unaffected because its denominator counts every channel.

| Month | App | Other | Phone | Phone + Other |
|---|---|---|---|---|
| Apr 2024 | 9,393 | 27,182 | 10,243 | 37,425 |
| May 2024 | 10,347 | 34,801 | 3,138 | 37,939 |
| Jun 2024 | 12,872 | 40,873 | 951 | 41,824 |
| Sep 2024 | 10,233 | 32,079 | 457 | 32,536 |
| Oct 2024 | 7,637 | 30,896 | 0 | 30,896 |

**Agencies were renamed in May 2023.** 23 agency names, with 151,193 requests between them, are not used after May 2023, and their work continues under new names: waste and recycling requests moved from "UEP - Waste and Recycling Services" (5,373 in April) to "OS - Waste and Recycling Services" (6,128 in June). A trend by agency across that month compares labels, not performance, so the drill-down shows the latest period.

**Three checks are within their tolerance.**

- 135,993 of 2,009,686 requests (6.8%) have no community, against a tolerance of 10%.
- 3,995 requests (0.2%) are marked Open but have a close date, against a tolerance of 0.5%.
- 5 of 1,376 call centre rows (0.4%) have more calls answered plus abandoned than offered, against a tolerance of 1%.

The other 52 checks pass.

## The synthetic service: do the methods work?

The ePermit service is generated with a release on October 1, 2025 that raised the completion rate by exactly 6.0 points. The A/B test estimated +6.1 points (95% CI 4.1 to 8.1), the interrupted time series +8.0 (5.2 to 10.7) and before and after +7.0 (5.7 to 8.3): all three intervals contain the truth. Over 200 fresh synthetic datasets, the intervals contained it 96.5%, 94.0% and 91.5% of the time. The feedback themes found agree with the seven planted themes with an adjusted Rand index of 0.970, and the drop in address lookup complaints after the release, from 17.2% to 5.3% of comments, is recovered. [Methods](methods.md) has the details.

## How close the demo's sample comes

The demo runs on a 5% random sample of the 311 requests, weighted up. Against the full data:

| KPI | Demo (5% sample) | Full data |
|---|---|---|
| 311 service requests, Nov 2026 | 36,120 | 37,489 |
| Closed within 30 days, Oct 2026 | 88.2% | 89.4% |
| Median days to close, Sep 2026 | 3.0 days | 2.0 days |
| App share, Nov 2026 | 16.2% | 16.7% |

The contact centre, alis.alberta.ca and ePermit results are identical, because those files are complete in the sample. Totals land within a few percent; the median, a whole number of days, can move by a day; and which single month is flagged as unusual can differ. The full data is the one to report from.
