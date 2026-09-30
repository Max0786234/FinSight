# P4 Python KPI Analysis

## Inputs and outputs

`python -m finsight.p4` reads the existing PostgreSQL P3 views through `create_configured_engine()` and Pandas. It does not read raw SEC files or rebuild P2 data. Inputs are `company_period_financial_metrics`, `company_period_kpi_comparison`, `quarterly_growth_metrics`, `financial_variance_inputs`, `annual_financial_trends`, `financial_time_series_inputs`, and `assets_liabilities_cash`.

The command writes CSVs under `data/analytics/`:

- `company_kpi_observations.csv`: long-form normalized observations with company, CIK, fiscal period, metric, unit, source tag, accession, and calculation method.
- `company_period_kpis.csv`: P3 company-period KPI comparison, including margins and balance-sheet context.
- `company_kpi_summary.csv`: latest available observation independently for each company/metric; every row retains its actual period.
- `growth_analysis.csv`: P3 QoQ/YoY percentages plus direction labels (`increasing`, `decreasing`, `flat`, or `unavailable`).
- `profitability_analysis.csv`: company-period revenue, operating/net income, P3 margins, growth, and amount variances.
- `cash_flow_analysis.csv`: available OCF, CapEx, and R&D observations with P3 period comparisons and trend labels.
- `cash_position_analysis.csv`: cash instant observations, including fiscal Q4 when present.
- `annual_trends.csv`, `variance_inputs.csv`, and `time_series_inputs.csv`: transparent P3 inputs retained for future analysis.

## Definitions and handling

- Revenue, operating income, net income, and margins come directly from `company_period_kpi_comparison`; Python does not recompute margins.
- QoQ and YoY percentages and amount variances come directly from `quarterly_growth_metrics` and `financial_variance_inputs`. Python adds only direction labels based on the sign of the SQL percentage: positive is increasing, negative decreasing, zero flat, and SQL `NULL` unavailable.
- Cash flow, CapEx, and R&D remain long-form metric observations so sparse coverage is explicit. Cash balance is kept as a separate instant observation, not combined with flow metrics.
- The company summary selects the latest available period separately per company and metric. It is not a cross-company ranking and does not imply the rows share a common fiscal date.
- Annual values remain exactly as supplied by P3. `observed_flow_sum` is an observed-quarter subtotal; `complete_fiscal_year_flow` stays `NULL` unless the SQL view finds all four quarters. Python does not annualize, fill gaps, or synthesize Q4.
- Missing SQL baselines remain Pandas nulls; no zero filling or interpolation is performed. Trend labels describe only the available P3 comparison, not a forecast or causal claim.
- P3's percentage-change denominator convention (absolute prior-value magnitude) is retained. For loss periods it should be interpreted as directional change relative to the prior magnitude, not conventional positive-base growth.

## Validation and limitations

`tests/test_kpi_analysis.py` checks direction labels, null preservation, CSV shape, latest-period selection, and agreement with live PostgreSQL P3 values for Apple FY2025 Q2. The Python layer deliberately performs presentation reshaping only; SQL remains authoritative for margins, growth, amount variances, and annual completeness. The results inherit P3's sparse metric coverage, missing Q4 flow values, and fiscal calendars.