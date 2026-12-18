# Model card and evaluation protocol

## Decision and target

At 10 a.m. IST on D−1, estimate the highest **power supplied** on calendar day D in MW. An analyst could review unusually high scenarios. Unsupplied demand is outside this label. The regions are Delhi, Gujarat, Karnataka, Maharashtra, Punjab, Tamil Nadu, Uttar Pradesh and West Bengal. Individual peaks can occur at different times.

## Data contract

The 3,955 input rows contain 3,900 distinct dates. There are 236 absent calendar days and ten conflicting dates after selecting the eight columns. Excluding conflicting dates leaves 3,890 observed dates. Every region uses the same calendar and date-only cutoff.

For target D, use D−29 through D−2. D−29, D−7 and D−2 must exist. Fill at most two other gaps from earlier readings within the window. Reject the request if any required day is missing. Training skips ineligible examples and never fills target labels. The archive yields **25,600 eligible examples**. See the [audit and skipped rows](../reports/evaluation.json).

## Selection and test

| Phase | Dates or cutoffs | Examples |
| --- | --- | ---: |
| Expanding validation | Fit through 30 December of prior year at latest, evaluate eligible days of 2020, 2021 and 2022 separately | 1,432 / 2,176 / 2,800 |
| Fit selected family | Available historical labels through 30 December 2022 | 21,760 |
| Upper estimate calibration | 1 January through 29 June 2023 | 1,408 |
| Final holdout | 1 July 2023 through 28 April 2024 | 2,424 |

Validation reuses earlier training years across folds. Counts across phases do not add up to the panel size. Missing dates severely reduce eligible validation rows in 2020. In particular, the last eligible training example for the 2021 fold is 1 August 2020. The final test covers every region on all 303 dates. Each prediction uses only the history available by its issue time. The corrected archive cannot establish when individual revisions first appeared.

| Approach | Pooled validation WAPE |
| --- | ---: |
| Same weekday last week | 6.78% |
| Last completed day | 5.05% |
| Average of both | 5.01% |
| Ridge regression | 4.37% |
| Histogram gradient boosting | **4.10%** |

Use the trailing seven-day mean to scale per-region lags and the label. Include relative trends, dispersion, day of week, annual cycle, region and missing count. Invert scaling for MW forecasts. The tree model minimizes absolute error in relative units. WAPE evaluates aggregate errors in original units. Observed future weather and future grid totals never enter the model.

Release requires at least 5% relative validation WAPE improvement over the strongest validation baseline. Reject any candidate whose regional WAPE exceeds that baseline's by more than 10% relative. These are project assumptions. Both thresholds must be renegotiated for an actual planning workflow. The selected family cleared the pooled requirement with an 18.05% reduction. Future releases must also beat the active version on compatible validation results.

## Interpreting the metrics

WAPE = 100 × sum of absolute errors / sum of actual values. Larger regions contribute more. MAE gives the typical absolute error scale in MW. Positive bias means the model overpredicts on average. The holdout bias was +88 MW. The largest absolute overestimate was 6,083 MW in Gujarat on 27 November 2023.

For each region, find the empirical 90th percentile of signed calibration errors divided by the trailing mean. Clip this offset at zero, multiply it by the forecast day's historical scale and add it to the point forecast. The resulting upper scenario is a heuristic with no guarantee under distribution changes.

| Region | Model WAPE | Baseline WAPE | Upper coverage |
| --- | ---: | ---: | ---: |
| Delhi | 5.12% | 5.99% | 95.05% |
| Gujarat | 3.96% | 5.14% | 85.81% |
| Karnataka | 4.18% | 5.61% | 84.82% |
| Maharashtra | 2.81% | 3.42% | 84.16% |
| Punjab | 6.82% | 8.03% | 94.72% |
| Tamil Nadu | 3.21% | 4.42% | 91.75% |
| Uttar Pradesh | 3.94% | 4.50% | 92.41% |
| West Bengal | 4.86% | 5.99% | 93.73% |

**Limitations.** Coverage varies by region and month. Calibration uses only part of one year. Investigate archived weather forecasts and holiday calendars, then evaluate on a new future window. Reusing this published holdout to tune alternatives would bias the result. Do not use the demo for dispatch, procurement or safety decisions.
