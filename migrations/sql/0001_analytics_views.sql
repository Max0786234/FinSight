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

CREATE OR REPLACE VIEW financial_variance_inputs AS
WITH flow_facts AS (
    SELECT c.company,
           p.cik,
           p.fiscal_year,
           p.fiscal_quarter,
           p.period_end,
           p.fiscal_year * 4 + CAST(SUBSTRING(p.fiscal_quarter FROM 2) AS INTEGER) AS fiscal_quarter_index,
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
), comparisons AS (
    SELECT current_fact.*,
          previous_quarter.actual_value AS previous_fiscal_quarter_value,
          previous_year.actual_value AS same_fiscal_quarter_prior_year_value
    FROM flow_facts current_fact
    LEFT JOIN flow_facts previous_quarter
      ON previous_quarter.cik = current_fact.cik
     AND previous_quarter.metric_code = current_fact.metric_code
     AND previous_quarter.unit = current_fact.unit
     AND previous_quarter.fiscal_quarter_index = current_fact.fiscal_quarter_index - 1
    LEFT JOIN flow_facts previous_year
      ON previous_year.cik = current_fact.cik
     AND previous_year.metric_code = current_fact.metric_code
     AND previous_year.unit = current_fact.unit
     AND previous_year.fiscal_year = current_fact.fiscal_year - 1
     AND previous_year.fiscal_quarter = current_fact.fiscal_quarter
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

CREATE OR REPLACE VIEW financial_time_series_inputs AS
WITH ordered_facts AS (
    SELECT c.company,
           p.cik,
           p.fiscal_year,
           p.fiscal_quarter,
           p.period_end,
           p.fiscal_year * 4 + CAST(SUBSTRING(p.fiscal_quarter FROM 2) AS INTEGER) AS fiscal_quarter_index,
           f.metric_code,
           f.data_type,
           f.value,
           f.unit,
           f.source_tag,
           f.taxonomy_version,
           f.source_adsh,
           f.calculation_method,
           LAG(f.value, 1) OVER history AS previous_observation_value,
           LAG(p.fiscal_year * 4 + CAST(SUBSTRING(p.fiscal_quarter FROM 2) AS INTEGER), 1) OVER history
               AS previous_observation_quarter_index,
           LAG(f.value, 4) OVER history AS fourth_previous_observation_value,
           LAG(p.fiscal_year * 4 + CAST(SUBSTRING(p.fiscal_quarter FROM 2) AS INTEGER), 4) OVER history
               AS fourth_previous_observation_quarter_index,
           COUNT(*) OVER (
               PARTITION BY p.cik, f.metric_code, f.unit
               ORDER BY p.fiscal_year, p.fiscal_quarter, p.period_end
               ROWS BETWEEN 4 PRECEDING AND 1 PRECEDING
           ) AS prior_observation_count,
           AVG(f.value) OVER (
               PARTITION BY p.cik, f.metric_code, f.unit
               ORDER BY p.fiscal_year, p.fiscal_quarter, p.period_end
               ROWS BETWEEN 4 PRECEDING AND 1 PRECEDING
           ) AS prior_four_observation_average
    FROM financial_facts f
    JOIN financial_periods p ON p.id = f.financial_period_id
    JOIN companies c ON c.cik = p.cik
    WINDOW history AS (
        PARTITION BY p.cik, f.metric_code, f.unit
        ORDER BY p.fiscal_year, p.fiscal_quarter, p.period_end
    )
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
       CASE WHEN previous_observation_quarter_index = fiscal_quarter_index - 1
            THEN previous_observation_value END AS previous_contiguous_quarter_value,
       CASE WHEN fourth_previous_observation_quarter_index = fiscal_quarter_index - 4
            THEN fourth_previous_observation_value END AS same_fiscal_quarter_prior_year_value,
       prior_observation_count,
       prior_four_observation_average,
       source_tag,
       taxonomy_version,
       source_adsh,
       calculation_method
FROM ordered_facts;