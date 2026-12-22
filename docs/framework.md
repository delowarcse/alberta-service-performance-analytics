# Performance framework

The framework answers three questions about a public service, in this order: is it doing what it set out to do, is that changing, and did the things we changed make a difference. It rests on one rule: every KPI is defined once, in writing, before anyone computes it, and the same definition is used everywhere the number appears.

## The logic model

A logic model reads a service from what it spends to what changes for the people it serves. Placing each KPI at one stage keeps a report honest about what the service controls and what it only influences.

| Stage | Question | Demo KPIs |
|---|---|---|
| Inputs | What does the service spend? | ePermit cost per completed renewal |
| Activities | What does it do with those resources? | ePermit form errors per start |
| Outputs | What does it deliver? | 311 requests; calls offered; alis.alberta.ca sessions; pages per session; ePermit sessions |
| Outcomes | What changes for the people served? | 311 requests closed within 30 days; median days to close; share made in the app; share of calls answered; share abandoned; speed of answer; share of alis.alberta.ca sessions from Alberta; ePermit completion rate; minutes to complete; satisfaction |

Outputs measure volume and are usually `neutral`: more requests are not better or worse in themselves. Outcomes carry a direction and, where a standard exists, a target. Long-term impacts, such as whether residents trust City services more, need survey or linked data that these sources do not hold, so the demo stops at outcomes.

## What a KPI must state

Each entry in the KPI file is a small contract. Before a KPI is computed it must say:

| Element | Why |
|---|---|
| Definition and formula | So two analysts computing it get the same number |
| Plain-language meaning | So a reader who is not an analyst knows what a rise means |
| Direction | So the dashboard can say "better" or "worse" rather than "up" or "down" |
| Unit and reporting frequency | So values are formatted and compared like with like |
| Target, tolerance and the target's origin | So "met" means something, and an illustrative target is never mistaken for a commitment |
| Maturity | So a period is not reported before its data can be final |
| Breakdowns | So a change can be traced to the part of the service it came from |
| Data source and owner | So every number has a source to check and a person to answer for it |
| Logic model stage | So outputs are not reported as if they were outcomes |

The [KPI dictionary](kpis.md) is generated from the file, so the published definitions are always the ones in use. A change to a definition is a change to one file, reviewed like any other change, and every output follows.

## Targets and status

Each period's value is compared with its target:

- **Met**: at or beyond the target, in the better direction.
- **Near target**: short of the target by no more than the tolerance. The tolerance makes "just short" visible as its own state, so a service at 89.4% against 90% is not reported in the same breath as one at 70%.
- **Not met**: further short than the tolerance.
- **No target**: the KPI describes rather than judges.

The demo's targets are illustrative. The publishers of these datasets set no targets in them, so each demo target is a plausible service standard chosen to show how status is reported, and its `target_note` says so. In a real deployment, targets come from the program's published service standards or business plan, and the note cites them.

Status is always shown with an icon and a word as well as a colour, so it reads in greyscale and for colour-blind readers.

## Reading a KPI over time

One month's change is mostly noise and season. For each KPI the framework reports, in this order:

1. **The latest reportable period** and its status. Recent periods that are still maturing are shown as provisional, and the headline status always comes from a period whose data can be final.
2. **The change from the previous period and from the same period a year earlier.** The year-on-year comparison removes the season; the period-on-period one shows the latest move.
3. **The trend**: the typical change per year after removing the seasonal pattern, and whether it is distinguishable from no trend.
4. **The yearly pattern**: whether there is one, how strong it is, and its peak and trough.
5. **Unusual periods**: values further from the trend and season than chance would explain, worth a question before anyone acts on them.

[Methods](methods.md) explains how each is computed, and the dashboard writes each KPI's summary in a sentence.

## Templates for a new service

`perf init` without `--data` writes a KPI file with the five measures most public services report, ready to adapt:

| Template | Measures | Stage |
|---|---|---|
| Volume | Applications, requests or visits per period | output |
| Completion rate | Share of started applications completed | outcome |
| Wait time | Median days from submission to decision | outcome |
| Satisfaction | Mean survey rating | outcome |
| Cost per transaction | Operating cost over completed transactions | input |

## Accountability

Every KPI names an owner: a role, not a person, so the definition survives staff changes. In the demo the owners are roles in an illustrative accountability model. In practice the owner agrees the definition and target, answers for the number in reporting, and approves changes to either.
