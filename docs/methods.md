# Methods

How each number is made, and the checks that show the methods work. Every figure on this page comes from running the code, with the command given.

## Computing a KPI

**Periods.** Days, weeks (starting Monday), months, quarters and years follow the calendar; fiscal quarters and years start in the month set by `fiscal_year_start_month` (April by default). A row belongs to the period that contains its `date`.

**Values.** A KPI is either one aggregate SQL expression (`sum(requests)`, `median(days_to_close)`, `avg(satisfaction)`) or a ratio. A ratio sums its numerator and its denominator over the period and then divides, so a busy day weighs more than a quiet one; it never averages daily rates. Numerator and denominator may come from different facts, as in cost per completed renewal (monthly costs over completed sessions). A period with no rows counts as zero for a count and as unknown otherwise.

**Samples.** A source that is a random sample carries a weight, and measures multiply by it. The demo's 311 requests are a 5% simple random sample with `sample_weight` 20, so weighted counts estimate the real totals and shares are unbiased.

**Complete, mature, reportable.** A period is *complete* when the data covers all of it, and *mature* when `maturity_days` have passed between its end and the last date in the data. Only periods that are both, and have a value, are *reportable*: they get the headline status, and only they feed the trend, the seasonality and the anomaly flags. The share of 311 requests closed within 30 days therefore reports October 2026 at most, from data that runs to the end of November.

**Breakdowns.** The same computation runs for every member of each dimension listed in the KPI. For a ratio, the drill-down leaves out members with fewer than 30 cases in the denominator, whose rates are mostly noise, and says how many it left out.

## Trend, seasonality and unusual periods

These run on each KPI's reportable periods, in `metrics.analyse`.

**Seasonality.** STL (seasonal-trend decomposition using LOESS; Cleveland et al., 1990) splits the series into trend, seasonal and remainder parts, with a cycle of 12 months, 4 quarters, 52 weeks or 7 days. It needs two full cycles and one more period (25 months, 9 quarters). The pattern's strength is 1 minus the variance of the remainder over the variance of the seasonal part plus remainder (Wang, Smith and Hyndman, 2006): strong from 0.6, moderate from 0.3, weak below. Because STL finds some seasonal shape even in noise, the pattern is only reported when it passes the F-test for stable seasonality used in X-11 and X-13ARIMA-SEATS: a one-way analysis of variance of the detrended values by month (or quarter), at the 0.1% level.

**Trend.** A Theil-Sen slope, with its 95% interval, on the seasonally adjusted values, so that a summer peak is not read as a rise. The trend is called rising or falling when the Mann-Kendall test (Kendall's tau) rejects no trend at the 5% level, and flat otherwise. It is reported per year, in the KPI's units or as a percentage of its mean. At least 6 reportable periods are needed, with no more than 10% of the span missing.

**Unusual periods.** A period is flagged when its remainder, after trend and season, is more than 3.5 robust standard deviations from the median: a robust z-score using the median absolute deviation (Iglewicz and Hoaglin, 1993), so the outlier does not inflate the yardstick it is measured against. For ratios, each remainder is first scaled by the square root of the period's denominator, as in a Laney p' chart, so a quiet month is not flagged just for being noisier. An outlier pulls the seasonal estimate for its month towards itself, which would make the same month in other years look unusual (an echo). So the most extreme value is replaced by a robust STL fit and the decomposition refitted, one value at a time, until nothing is beyond the threshold, in the spirit of the extreme-value replacement in X-11. A series with fewer than two full cycles gets no flags rather than flagging every peak season. Yearly series compare each year with the median of up to two years either side.

**How well this works.** `scripts/check_methods.py` simulates 400 monthly series of 60 months (a trend, a yearly cycle and noise) for each check:

```text
python scripts/check_methods.py
400 simulated monthly series of 60 months per check (seed 2026)
- false flags on clean series: 0.41% of periods
- outlier of 4 standard deviations: flagged in 65.0% of series; an echo in another year in 2.2%
- outlier of 6 standard deviations: flagged in 95.8% of series; an echo in another year in 1.5%
- outlier of 8 standard deviations: flagged in 100.0% of series; an echo in another year in 1.0%
- pure noise reported as seasonal: 1.5% with the F-test, 0.0% with a Kruskal-Wallis test at the same level
- a yearly cycle of 0.5 SD reported as seasonal: 13.0% with the F-test, 1.5% with a Kruskal-Wallis test at the same level
- a yearly cycle of 1 SD reported as seasonal: 66.5% with the F-test, 31.5% with a Kruskal-Wallis test at the same level
```

So a flag on a clean series is rare (about one period in 250), large outliers are found, and echoes are uncommon. The F-test reports a season in noise more often than its nominal 0.1%, but finds a real cycle of one noise standard deviation twice as often as the rank test, which is why it is used.

## Release impact

`impact.py` estimates how much a release moved a ratio KPI, such as completed over started forms, three ways. Each gives a 95% confidence interval.

**Before and after.** The rate over the 56 days before the release against the 56 days after, leaving out any experiment window. The days are grouped into seven-day blocks, because one day's noise carries into the next, and the variance of each rate comes from the spread across blocks (the linearisation estimator for a ratio), with a t interval. It is easy to explain, but anything else that changed over those weeks, such as a trend or the season, is mixed into the answer.

**Interrupted time series.** Segmented regression on seven-day bins counted from the release, so no bin straddles it, over the 91 days either side (widened by any excluded days, so an experiment does not shorten the baseline):

rate = b0 + b1 x time + b2 x after + b3 x time since release

b2, the level change at the release, is the effect; b3, the change in slope, is reported too. Bins are weighted by their number of cases. Setting `frequency: day` fits daily values instead, with weekday terms and Newey-West standard errors.

**A/B test.** When part of the traffic saw the change first, at random, the two arms are compared directly: the difference in proportions with an unpooled standard error for the interval and a pooled one for the z-test. The output adds the relative lift; the smallest effect the test had 80% power to detect; and a sample ratio check, a chi-square test of the split against the planned share, which flags broken randomisation or logging when p < 0.001.

**Do the methods find a known effect?** The synthetic ePermit service has a release on October 1, 2025 that raised the completion rate by exactly 6.0 points, after an A/B test in September. On the demo data:

| Method | Estimate | 95% interval | Contains 6.0 |
|---|---|---|---|
| A/B test | +6.1 points | 4.1 to 8.1 | yes |
| Interrupted time series | +8.0 points | 5.2 to 10.7 | yes |
| Before and after | +7.0 points | 5.7 to 8.3 | yes |

One draw can be lucky, so the demo config also re-runs every method on 200 fresh datasets from the same generator, with the same true effect, and counts how often each interval contains it (`simulation` in the impact config):

| Method | Coverage (nominal 95%) | Bias (points) | Mean interval width (points) | RMSE (points) |
|---|---|---|---|---|
| A/B test | 96.5% | -0.03 | 3.91 | 0.99 |
| Interrupted time series | 94.0% | -0.01 | 5.13 | 1.30 |
| Before and after | 91.5% | +0.19 | 2.54 | 0.70 |

The A/B test and the time series are calibrated. Before and after has the narrowest interval but undercovers, because its estimate carries whatever else changed. The defaults were chosen this way: with `frequency: day`, the same 200 releases gave the time series 88.5% coverage, because daily errors are correlated and Newey-West corrects that too little in samples this small.

Reproduce with `perf run --config configs/demo.yaml`; the numbers are in `outputs/demo/impact.json`.

## Feedback themes

`feedback.py` groups free-text comments by the words they share, offline:

1. Identical comments are counted once, so a few frequent phrasings such as "Easy" do not split into themes of their own. Every copy still gets the theme of its wording.
2. Each distinct comment becomes a TF-IDF vector of its words and word pairs, without common English words.
3. Average-linkage hierarchical clustering on cosine distance joins the most alike comments step by step into a tree. Cutting the tree gives the themes: `n_themes` of them, or with `auto`, the cut where the next join would bring together groups much less alike than any join before it.
4. Each theme is labelled with the terms most over-represented in it and shown with the comments closest to its centre, after masking anything that looks like an email address, phone number, postal code or long number.
5. Theme shares are compared across groups, such as the old and new form, with a chi-square test and a 95% interval for the change in each theme's share.

**Does it find the right themes?** The synthetic survey plants seven themes in 10,411 comments (636 distinct wordings). With `n_themes: 7`, the themes found agree with the planted ones with an adjusted Rand index of 0.970 (1 is perfect agreement, 0 what chance would give), homogeneity 0.946 and completeness 0.951, and each of the 7 planted themes is the main topic of one theme found. The share of comments about the address lookup fell from 17.2% on the old form to 5.3% on the new (-11.9 points, 95% CI -13.1 to -10.6), as planted.

**How many themes?** Agreement with the planted themes at each number of themes:

| Themes | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 |
|---|---|---|---|---|---|---|---|---|
| Adjusted Rand index | 0.716 | 0.859 | 0.895 | 0.948 | 0.970 | 0.825 | 0.822 | 0.816 |

`auto` would have chosen 9, splitting two real themes. That is why the demo sets 7, and why `auto` is a starting point: read each theme's examples, then fix `n_themes`. Reproduce with `python scripts/findings.py outputs/demo`.

**Limits.** TF-IDF groups comments that share words, so comments describing the same problem in entirely different words can land in different themes, and a theme's label is its most typical words, not a summary.

**Optional theme names from Claude.** With `summarizer: anthropic` (and the `anthropic` extra installed and an API key set), each theme's masked examples and top terms, and nothing else, are sent to Claude to write a short name and a one-sentence summary. Results are cached in the output folder. If the call fails or no key is set, the term labels stay and the run continues. It is off by default.

## Data quality

`quality.py` validates every source with pandera before any KPI is computed. Column checks and row rules each pass, warn (failures within the stated tolerance) or fail. Completeness is the share of non-missing values in every column, reported whether or not a check covers it, because a gap is not always a fault: the demo's survey comments are 45% complete because most people leave the box empty. Freshness compares each source's newest date with `as_of`. The worst status of any check is the source's status, and the worst source's is the run's.
