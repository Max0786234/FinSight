# P3 SQL Analytics

## Deployment

Views are managed by Alembic (`python -m alembic upgrade head`); `python -m finsight.p3_sql` re-applies the current definitions. This command executes only `sql/analytics_views.sql`; it does not read SEC files, rebuild P2 facts, or run tests. The views reference the existing P2 schema and are replaceable without rebuilding tables.

## Views and assumptions

- Existing `quarterly_revenue`, `quarterly_operating_income`, `quarterly_net_income`, and `quarterly_cash_flow` remain the direct quarterly flow views. Existing `assets_liabilities_cash` covers instant balance-sheet facts. `quarterly_capex` and `quarterly_rd` add the remaining flow metrics.
- `company_period_kpi_comparison` pivots revenue, operating income, net income, assets, liabilities, and cash to one row per company fiscal quarter. Operating and net margins are `100 * income / revenue`, calculated only when numerator and denominator units match; zero or unavailable revenue yields `NULL`.
- `financial_variance_inputs` provides actuals, previous-quarter values, same-fiscal-quarter prior-year values, amount variances, and percentage changes. Percentage changes divide by the absolute prior value; a missing or zero baseline yields `NULL`. This convention keeps loss-to-profit changes directionally interpretable but is not conventional positive-base growth for loss periods.
- `quarterly_growth_metrics` filters those comparisons to revenue, operating income, and net income. Comparison baselines are chosen by `period_end`, not by SEC fiscal labels (which are not chronological for NVIDIA): the QoQ baseline is the metric's previous observation only if it is 70–110 days earlier, and the YoY baseline is the nearest earlier observation with the same fiscal-quarter label 330–400 days earlier. Missing quarters are not skipped: Q1 QoQ values remain `NULL` when the preceding Q4 flow is unavailable.
- `annual_financial_trends` reports the sum and count of observed Q1-Q3 flow facts. It exposes `complete_fiscal_year_flow` only if all four quarters are present; with the current policy that does not synthesize Q4, full-year flow values remain `NULL`. For instant metrics it reports the fiscal-Q4 period-end value when present.
- `financial_time_series_inputs` exposes normalized observations, the previous-quarter and prior-year values under the same date rules, and a trailing average over up to four prior observations ordered by `period_end`. The average is observation-based, not guaranteed to span four contiguous quarters. These fields are inputs only; this view does not forecast, score anomalies, or infer missing observations.

All views preserve sparsity from the normalized facts. No metric is imputed, Q4 flow is not invented, and the underlying `source_tag`, accession, calculation method, and units remain available through the existing long-form metrics view or direct facts table. Percentage fields are rounded to four decimal places for readable SQL output; base amounts retain their stored precision.

## Live PostgreSQL verification

Applied with `python -m finsight.p3_sql` against the P2 `finsight` database. The SQL in `sql/p3_validation_queries.sql` was then executed statement-by-statement against PostgreSQL.

| View | Rows | Duplicate natural-key groups |
| --- | ---: | ---: |
| `quarterly_revenue` | 124 | 0 |
| `quarterly_operating_income` | 124 | 0 |
| `quarterly_net_income` | 124 | 0 |
| `quarterly_cash_flow` | 108 | 0 |
| `assets_liabilities_cash` | 452 | 0 |
| `company_period_financial_metrics` | 1,151 | 0 |
| `quarterly_capex` | 105 | 0 |
| `quarterly_rd` | 114 | 0 |
| `company_period_kpi_comparison` | 124 | 0 |
| `financial_variance_inputs` | 699 | 0 |
| `quarterly_growth_metrics` | 372 | 0 |
| `annual_financial_trends` | 432 | 0 |
| `financial_time_series_inputs` | 1,151 | 0 |
| `financial_ratios` | 168 | 0 |

Margin checks found zero cases where revenue and income were both present, units matched, revenue was nonzero, but the corresponding margin was unexpectedly `NULL`. Growth checks found zero rate `NULL`s when a nonzero comparison baseline existed. Missing QoQ/YoY baselines remain `NULL` by design; for example, QoQ baselines are absent for 48-59 rows per flow metric and prior-year baselines for 33-36 rows, reflecting the observed coverage window, sparse metric availability, and unavailable Q4 flow facts. The full-year flow completeness check found zero complete flow-year rows and at most three observed quarters per fiscal year, so `complete_fiscal_year_flow` remains `NULL` as intended. The annual view contained 117 Q4 instant balance-sheet observations.

Representative Apple FY2025 Q2 output (`2025-03-31`): revenue `$95,359,000,000`; operating income `$29,589,000,000`; net income `$24,780,000,000`; operating margin `31.0291%`; net margin `25.9860%`; assets `$331,233,000,000`; liabilities `$264,437,000,000`; cash `$28,162,000,000`. Revenue QoQ variance was `-$28,941,000,000` (`-23.2832%` of prior-quarter magnitude) and YoY variance was `$4,606,000,000` (`5.0753%` of prior-year magnitude). The `financial_time_series_inputs` view returns 1,151 observations and 104 observations without prior history.

These are coverage-aware SQL outputs, not forecasts, anomaly scores, or causal explanations. Annual observed flow sums are partial sums of available quarters until a fourth quarter is explicitly supported by a separately validated method.

## Financial ratios

`financial_ratios` (migration `0003`) has one row per company fiscal period (168 rows): free cash
flow (operating cash flow − CapEx), FCF margin, R&D and CapEx intensity, liabilities/assets and
cash/liabilities. A ratio is `NULL` when an input is missing, units differ, or the denominator is
zero. P5 re-verifies every ratio with an independent `Decimal` recomputation (0 mismatches). See
`DATABASE_DESIGN.md`.
