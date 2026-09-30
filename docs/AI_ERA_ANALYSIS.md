# P6 AI-Era Financial Analysis

## Objective and scope

P6 describes financial trajectories during the post-2023 AI expansion period. It identifies observed patterns that coincided with the period; it does not test whether AI activity caused them.

The calendar observation window is 2023-01-01 through 2026-06-30, inclusive, using actual `period_end` dates. SEC source extract folder names and issuer fiscal-year labels do not define this window. The current P4 outputs contribute 159 company-period rows across all 12 candidate companies, with observed period ends from 2023-01-31 through 2026-05-31. A period dated before 2023-01-01 is excluded from trajectory outputs, but may be used as a labeled comparison baseline for the first in-window observation. No period after 2026-06-30 is included.

No companies are removed or classified into AI-exposed/control groups. The available project scope does not provide a verified company-level AI-exposure taxonomy, so cross-company summaries describe the full existing company universe rather than implying comparable AI exposure.

## Inputs and outputs

Run `py -m finsight.p6` from the project root. The command reads the existing P4 files only; it does not connect to or write to PostgreSQL, rebuild P2 facts, modify P3 views, or regenerate P4 outputs.

Inputs from `data/analytics/`:

- `company_kpi_observations.csv` supplies actual metric values, company/period identifiers, units, source tags, taxonomy versions, accessions, and calculation methods.
- `company_period_kpis.csv` supplies P3-computed revenue, income, and operating/net margin values. P6 preserves these margin values and does not recalculate them.

Outputs, also written to `data/analytics/`:

- `ai_era_company_trajectories.csv`: one wide row per company and observed fiscal period, retaining all 12 companies and period identifiers; unavailable flow values remain blank. Each included flow metric carries its SEC source metadata.
- `ai_era_growth_analysis.csv`: long-form actuals and comparison baselines for revenue, operating income, net income, operating cash flow, CapEx, R&D, operating margin, and net margin.
- `ai_era_profitability_analysis.csv`: revenue, operating income, net income, P4 margins, amount changes, percentage changes, and margin percentage-point changes.
- `ai_era_cross_company_summary.csv`: metric coverage, row-pooled QoQ/YoY medians, and one-observation-per-company endpoint medians; this is descriptive and is not a ranking or exposure-group comparison.

## Metrics and calculations

- Revenue, operating income, and net income are evaluated as flows, alongside operating cash flow, CapEx, and R&D where available.
- Operating and net margins are taken unchanged from the P4 `company_period_kpis.csv` export. Their period changes are expressed in percentage points.
- QoQ comparisons use the immediately preceding observed company period only when actual period ends are 70–110 days apart. If that period's metric is missing, the comparison remains unavailable; P6 does not reach past it to find a value.
- YoY comparisons use the nearest earlier observation with the same SEC fiscal-quarter label only when actual period ends are 330–400 days apart. `fiscal_year` is not used to order periods or select the year-over-year baseline. These date tolerances include every adjacent-period and same-quarter annual gap observed in the P4 input set (89–92 and 365–366 days, respectively).
- Flow amount change is current actual minus the observed baseline. Percentage change divides that amount by the absolute baseline magnitude and is unavailable when the baseline is missing or zero, retaining P3's convention. For loss-period baselines, the percentage is directional relative to the magnitude, not conventional positive-base growth.
- Cross-company endpoint change compares each company's first and last available value inside the window. Endpoint dates may differ by company and metric. The summary reports the unweighted median of those within-company changes and the number of companies with comparable endpoints.
- The QoQ/YoY median fields pool all available company-period comparisons for that metric, with each comparison row weighted equally. They are not medians of company-level medians; a company with more available comparisons contributes more rows and therefore more weight.
- For flow metrics, each company's beginning-to-end endpoint percentage change is rounded to four decimal places before the median across companies is calculated. This is a presentation/aggregation convention; it does not alter source values or the underlying endpoint observations. The resulting median can differ in the last decimal place from taking the median of unrounded company changes and rounding only once. Endpoint margin movements are percentage-point changes, not percentages.

Measured in-window coverage (159 company-period cells):

| Metric | Observed values | Companies with observations |
| --- | ---: | ---: |
| Revenue | 121 | 12 |
| Operating income | 121 | 12 |
| Net income | 121 | 12 |
| Operating margin | 121 | 12 |
| Net margin | 121 | 12 |
| Operating cash flow | 105 | 12 |
| CapEx | 102 | 12 |
| R&D | 111 | 11 |

R&D remains unavailable for Amazon in the current mapped facts. The output reports it as missing instead of borrowing another concept or excluding the company.

## Data and provenance rules

- Periods are sorted by `period_end` within CIK. SEC fiscal labels are retained as identifiers, not used as chronology keys; this includes NVIDIA's verified non-calendar fiscal-year pattern.
- Original company, CIK, fiscal year, fiscal quarter, period end, metric, unit, source accession, tag, taxonomy version, and calculation method are retained in the outputs where applicable. Margin rows retain numerator and revenue source accessions; their complete fact metadata is available on the same company-period trajectory row.
- Missing values remain null. P6 does not synthesize quarters, fill Q4 flows, interpolate, annualize partial flows, or substitute zero for an unavailable baseline.
- Instant balance-sheet observations remain distinct from flow metrics. P6's comparative indicators are scoped to the metrics listed above; assets, liabilities, and cash balances are not included in the cross-company trend summary.
- A sparse metric is reported only for its observed company-periods; the company remains present in the trajectory panel even when that metric is unavailable.

## Interpretation and limitations

These outputs report observed financial values and descriptive changes during the AI expansion period. They do not identify when a company adopted AI, measure AI-related spending or revenue, adjust for acquisitions, prices, product mix, macroeconomic conditions, accounting changes, or other business factors, and do not estimate a counterfactual. The 12-company universe is not a random or AI-exposure-matched sample. Unequal metric availability and issuer fiscal calendars limit direct comparisons.

SEC financial data alone cannot establish that AI caused observed financial outcomes. Any narrative should use terms such as “during the AI expansion period,” “coincided with,” or “was associated with,” and must distinguish observed metrics from interpretation. P6 does not claim causality, statistical significance, an AI effect, a forecast, or an anomaly.