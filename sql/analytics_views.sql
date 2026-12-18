CREATE OR REPLACE VIEW quarterly_capex AS
SELECT c.company, p.cik, p.fiscal_year, p.fiscal_quarter, p.period_end,
       f.value, f.unit, f.source_tag, f.source_adsh, f.calculation_method
FROM financial_facts f
JOIN financial_periods p ON p.id = f.financial_period_id
JOIN companies c ON c.cik = p.cik
WHERE f.metric_code = 'CAPEX' AND f.data_type = 'FLOW' AND p.fiscal_quarter <> 'Q4';

CREATE OR REPLACE VIEW quarterly_rd AS
SELECT c.company, p.cik, p.fiscal_year, p.fiscal_quarter, p.period_end,
       f.value, f.unit, f.source_tag, f.source_adsh, f.calculation_method
FROM financial_facts f
JOIN financial_periods p ON p.id = f.financial_period_id
JOIN companies c ON c.cik = p.cik
WHERE f.metric_code = 'R_AND_D' AND f.data_type = 'FLOW' AND p.fiscal_quarter <> 'Q4';

CREATE OR REPLACE VIEW company_period_kpi_comparison AS
SELECT c.company,
       p.cik,
       p.fiscal_year,
       p.fiscal_quarter,
       p.period_end,
       revenue.value AS revenue,
       revenue.unit AS revenue_unit,
       revenue.source_tag AS revenue_source_tag,
       revenue.calculation_method AS revenue_calculation_method,
       operating_income.value AS operating_income,
       operating_income.source_tag AS operating_income_source_tag,
       operating_income.calculation_method AS operating_income_calculation_method,
       net_income.value AS net_income,
       net_income.source_tag AS net_income_source_tag,
       net_income.calculation_method AS net_income_calculation_method,
       CASE
           WHEN revenue.unit = operating_income.unit
               THEN ROUND(100.0 * operating_income.value / NULLIF(revenue.value, 0), 4)
       END AS operating_margin_pct,
       CASE
           WHEN revenue.unit = net_income.unit
               THEN ROUND(100.0 * net_income.value / NULLIF(revenue.value, 0), 4)
       END AS net_margin_pct,
       assets.value AS total_assets,
       liabilities.value AS total_liabilities,
       cash.value AS cash,
      COALESCE(assets.unit, liabilities.unit, cash.unit) AS balance_sheet_unit,
      operating_income.unit AS operating_income_unit,
      net_income.unit AS net_income_unit
FROM financial_periods p
JOIN companies c ON c.cik = p.cik
LEFT JOIN financial_facts revenue
  ON revenue.financial_period_id = p.id AND revenue.metric_code = 'REVENUE'
LEFT JOIN financial_facts operating_income
  ON operating_income.financial_period_id = p.id AND operating_income.metric_code = 'OPERATING_INCOME'
LEFT JOIN financial_facts net_income
  ON net_income.financial_period_id = p.id AND net_income.metric_code = 'NET_INCOME'
LEFT JOIN financial_facts assets
  ON assets.financial_period_id = p.id AND assets.metric_code = 'TOTAL_ASSETS'
LEFT JOIN financial_facts liabilities
  ON liabilities.financial_period_id = p.id AND liabilities.metric_code = 'TOTAL_LIABILITIES'
LEFT JOIN financial_facts cash
  ON cash.financial_period_id = p.id AND cash.metric_code = 'CASH'
WHERE p.fiscal_quarter IN ('Q1', 'Q2', 'Q3');

-- Chronology rule (see docs/NVIDIA_PERIOD_MAPPING_DECISION.md): actual period_end is the only
-- time key. SEC fiscal_year labels are not monotonic for every issuer, so they are never used to
-- order periods or to find comparison baselines.
--   QoQ baseline: the metric's immediately preceding observation, only if 70-110 days earlier
--                 (a missing quarter is never skipped over).
--   YoY baseline: the nearest earlier observation with the same SEC fiscal-quarter label that is
--                 330-400 days earlier.
-- These tolerances match finsight/analytics/ai_era.py, so SQL and Python share one definition.
CREATE OR REPLACE VIEW financial_variance_inputs AS
WITH flow_facts AS (
    SELECT c.company,
           p.cik,
           p.fiscal_year,
           p.fiscal_quarter,
           p.period_end,
           f.metric_code,
           f.value AS actual_value,
           f.unit,
           f.source_tag,
           f.source_adsh,
           f.calculation_method
    FROM financial_facts f
    JOIN financial_periods p ON p.id = f.financial_period_id
    JOIN companies c ON c.cik = p.cik
    WHERE f.data_type = 'FLOW'
      AND p.fiscal_quarter IN ('Q1', 'Q2', 'Q3')
), ordered AS (
    SELECT flow_facts.*,
           LAG(actual_value) OVER history AS previous_observation_value,
           LAG(period_end) OVER history AS previous_observation_period_end
    FROM flow_facts
    WINDOW history AS (PARTITION BY cik, metric_code, unit ORDER BY period_end)
), comparisons AS (
    SELECT ordered.*,
           -- The casts keep every view column's type identical to the previous definition, so
           -- CREATE OR REPLACE VIEW can update an existing database in place (CASE drops typmods).
           CAST(CASE WHEN period_end - previous_observation_period_end BETWEEN 70 AND 110
                     THEN previous_observation_value END AS NUMERIC(30, 6)) AS previous_fiscal_quarter_value,
           prior_year.actual_value AS same_fiscal_quarter_prior_year_value
    FROM ordered
    LEFT JOIN LATERAL (
        SELECT candidate.actual_value
        FROM flow_facts candidate
        WHERE candidate.cik = ordered.cik
          AND candidate.metric_code = ordered.metric_code
          AND candidate.unit = ordered.unit
          AND candidate.fiscal_quarter = ordered.fiscal_quarter
          AND candidate.period_end BETWEEN ordered.period_end - 400 AND ordered.period_end - 330
        ORDER BY candidate.period_end DESC
        LIMIT 1
    ) prior_year ON TRUE
)
SELECT company,
       cik,
       fiscal_year,
       fiscal_quarter,
       period_end,
       metric_code,
       actual_value,
       unit,
       source_tag,
       source_adsh,
       calculation_method,
       previous_fiscal_quarter_value,
       actual_value - previous_fiscal_quarter_value AS variance_from_previous_quarter,
       ROUND(100.0 * (actual_value - previous_fiscal_quarter_value)
             / NULLIF(ABS(previous_fiscal_quarter_value), 0), 4)
           AS change_pct_of_previous_quarter_magnitude,
       same_fiscal_quarter_prior_year_value,
       actual_value - same_fiscal_quarter_prior_year_value AS variance_from_prior_year,
       ROUND(100.0 * (actual_value - same_fiscal_quarter_prior_year_value)
             / NULLIF(ABS(same_fiscal_quarter_prior_year_value), 0), 4)
           AS change_pct_of_prior_year_magnitude
FROM comparisons;

CREATE OR REPLACE VIEW quarterly_growth_metrics AS
SELECT company,
       cik,
       fiscal_year,
       fiscal_quarter,
       period_end,
       metric_code,
       actual_value,
       unit,
       previous_fiscal_quarter_value,
       change_pct_of_previous_quarter_magnitude AS qoq_growth_pct,
       same_fiscal_quarter_prior_year_value,
       change_pct_of_prior_year_magnitude AS yoy_growth_pct,
       source_tag,
       source_adsh,
       calculation_method
FROM financial_variance_inputs
WHERE metric_code IN ('REVENUE', 'OPERATING_INCOME', 'NET_INCOME');

CREATE OR REPLACE VIEW annual_financial_trends AS
SELECT c.company,
       p.cik,
       p.fiscal_year,
       f.metric_code,
       f.data_type,
       f.unit,
       COUNT(DISTINCT p.fiscal_quarter) FILTER (WHERE f.data_type = 'FLOW') AS observed_flow_quarters,
       SUM(f.value) FILTER (WHERE f.data_type = 'FLOW') AS observed_flow_sum,
       CASE
           WHEN f.data_type = 'FLOW'
            AND COUNT(DISTINCT p.fiscal_quarter) FILTER (WHERE f.data_type = 'FLOW') = 4
               THEN SUM(f.value) FILTER (WHERE f.data_type = 'FLOW')
       END AS complete_fiscal_year_flow,
       MAX(f.value) FILTER (WHERE f.data_type = 'INSTANT' AND p.fiscal_quarter = 'Q4')
           AS fiscal_year_end_instant_value,
       MAX(p.period_end) FILTER (WHERE f.data_type = 'INSTANT' AND p.fiscal_quarter = 'Q4')
           AS fiscal_year_end_period_end,
       COALESCE(
           COUNT(DISTINCT p.fiscal_quarter) FILTER (WHERE f.data_type = 'FLOW') = 4,
           FALSE
       ) AS is_complete_fiscal_year_flow
FROM financial_facts f
JOIN financial_periods p ON p.id = f.financial_period_id
JOIN companies c ON c.cik = p.cik
WHERE f.data_type = 'INSTANT'
   OR (f.data_type = 'FLOW' AND p.fiscal_quarter IN ('Q1', 'Q2', 'Q3'))
GROUP BY c.company, p.cik, p.fiscal_year, f.metric_code, f.data_type, f.unit;

-- Same chronology rule as financial_variance_inputs, applied to every metric (flows and instants).
-- The trailing average is observation-based: up to four earlier observations ordered by period_end.
CREATE OR REPLACE VIEW financial_time_series_inputs AS
WITH observations AS (
    SELECT c.company,
           p.cik,
           p.fiscal_year,
           p.fiscal_quarter,
           p.period_end,
           f.metric_code,
           f.data_type,
           f.value,
           f.unit,
           f.source_tag,
           f.taxonomy_version,
           f.source_adsh,
           f.calculation_method
    FROM financial_facts f
    JOIN financial_periods p ON p.id = f.financial_period_id
    JOIN companies c ON c.cik = p.cik
), ordered AS (
    SELECT observations.*,
           LAG(value) OVER history AS previous_observation_value,
           LAG(period_end) OVER history AS previous_observation_period_end,
           COUNT(*) OVER (history ROWS BETWEEN 4 PRECEDING AND 1 PRECEDING) AS prior_observation_count,
           AVG(value) OVER (history ROWS BETWEEN 4 PRECEDING AND 1 PRECEDING) AS prior_four_observation_average
    FROM observations
    WINDOW history AS (PARTITION BY cik, metric_code, unit ORDER BY period_end)
)
SELECT company,
       cik,
       fiscal_year,
       fiscal_quarter,
       period_end,
       metric_code,
       data_type,
       value,
       unit,
       CASE WHEN period_end - previous_observation_period_end BETWEEN 70 AND 110
            THEN previous_observation_value END AS previous_contiguous_quarter_value,
       CAST(prior_year.prior_year_value AS NUMERIC) AS same_fiscal_quarter_prior_year_value,
       prior_observation_count,
       prior_four_observation_average,
       source_tag,
       taxonomy_version,
       source_adsh,
       calculation_method
FROM ordered
LEFT JOIN LATERAL (
    SELECT candidate.value AS prior_year_value
    FROM observations candidate
    WHERE candidate.cik = ordered.cik
      AND candidate.metric_code = ordered.metric_code
      AND candidate.unit = ordered.unit
      AND candidate.fiscal_quarter = ordered.fiscal_quarter
      AND candidate.period_end BETWEEN ordered.period_end - 400 AND ordered.period_end - 330
    ORDER BY candidate.period_end DESC
    LIMIT 1
) prior_year ON TRUE;

-- Ratios computable from the standardized metrics, one row per company fiscal period.
--   free_cash_flow            = operating cash flow - capital expenditure. CapEx is the positive
--                               cash paid (PaymentsToAcquire...), so it is subtracted. Both inputs
--                               are quarterly amounts on the same basis (both reported or both YTD
--                               derived); Q4 flows are never synthesized, so Q4 flow ratios are null.
--   *_intensity_pct           = expense / revenue * 100
--   liabilities_to_assets_pct = total liabilities / total assets * 100 (period-end balances)
--   cash_to_liabilities_ratio = cash and equivalents / total liabilities
-- A ratio is null when an input is missing, units differ, or the denominator is zero.
CREATE OR REPLACE VIEW financial_ratios AS
SELECT c.company,
       p.cik,
       p.fiscal_year,
       p.fiscal_quarter,
       p.period_end,
       revenue.value AS revenue,
       ocf.value AS operating_cash_flow,
       capex.value AS capex,
       rnd.value AS r_and_d,
       assets.value AS total_assets,
       liabilities.value AS total_liabilities,
       cash.value AS cash,
       CASE WHEN ocf.unit = capex.unit THEN ocf.value - capex.value END AS free_cash_flow,
       CASE WHEN ocf.unit = capex.unit AND capex.unit = revenue.unit
            THEN ROUND(100.0 * (ocf.value - capex.value) / NULLIF(revenue.value, 0), 4)
       END AS free_cash_flow_margin_pct,
       CASE WHEN rnd.unit = revenue.unit
            THEN ROUND(100.0 * rnd.value / NULLIF(revenue.value, 0), 4)
       END AS r_and_d_intensity_pct,
       CASE WHEN capex.unit = revenue.unit
            THEN ROUND(100.0 * capex.value / NULLIF(revenue.value, 0), 4)
       END AS capex_intensity_pct,
       CASE WHEN liabilities.unit = assets.unit
            THEN ROUND(100.0 * liabilities.value / NULLIF(assets.value, 0), 4)
       END AS liabilities_to_assets_pct,
       CASE WHEN cash.unit = liabilities.unit
            THEN ROUND(cash.value / NULLIF(liabilities.value, 0), 4)
       END AS cash_to_liabilities_ratio
FROM financial_periods p
JOIN companies c ON c.cik = p.cik
LEFT JOIN financial_facts revenue
  ON revenue.financial_period_id = p.id AND revenue.metric_code = 'REVENUE'
LEFT JOIN financial_facts ocf
  ON ocf.financial_period_id = p.id AND ocf.metric_code = 'OPERATING_CASH_FLOW'
LEFT JOIN financial_facts capex
  ON capex.financial_period_id = p.id AND capex.metric_code = 'CAPEX'
LEFT JOIN financial_facts rnd
  ON rnd.financial_period_id = p.id AND rnd.metric_code = 'R_AND_D'
LEFT JOIN financial_facts assets
  ON assets.financial_period_id = p.id AND assets.metric_code = 'TOTAL_ASSETS'
LEFT JOIN financial_facts liabilities
  ON liabilities.financial_period_id = p.id AND liabilities.metric_code = 'TOTAL_LIABILITIES'
LEFT JOIN financial_facts cash
  ON cash.financial_period_id = p.id AND cash.metric_code = 'CASH';
