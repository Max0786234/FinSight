SELECT 'quarterly_revenue' AS view_name, COUNT(*) AS row_count FROM quarterly_revenue
UNION ALL SELECT 'quarterly_operating_income', COUNT(*) FROM quarterly_operating_income
UNION ALL SELECT 'quarterly_net_income', COUNT(*) FROM quarterly_net_income
UNION ALL SELECT 'quarterly_cash_flow', COUNT(*) FROM quarterly_cash_flow
UNION ALL SELECT 'quarterly_capex', COUNT(*) FROM quarterly_capex
UNION ALL SELECT 'quarterly_rd', COUNT(*) FROM quarterly_rd
UNION ALL SELECT 'company_period_kpi_comparison', COUNT(*) FROM company_period_kpi_comparison
UNION ALL SELECT 'financial_variance_inputs', COUNT(*) FROM financial_variance_inputs
UNION ALL SELECT 'quarterly_growth_metrics', COUNT(*) FROM quarterly_growth_metrics
UNION ALL SELECT 'annual_financial_trends', COUNT(*) FROM annual_financial_trends
UNION ALL SELECT 'financial_time_series_inputs', COUNT(*) FROM financial_time_series_inputs
ORDER BY view_name;

SELECT 'company_period_kpi_comparison' AS view_name, COUNT(*) AS duplicate_groups
FROM (
    SELECT cik, fiscal_year, fiscal_quarter, period_end
    FROM company_period_kpi_comparison
    GROUP BY cik, fiscal_year, fiscal_quarter, period_end
    HAVING COUNT(*) > 1
) duplicates
UNION ALL
SELECT 'financial_variance_inputs', COUNT(*)
FROM (
    SELECT cik, fiscal_year, fiscal_quarter, period_end, metric_code
    FROM financial_variance_inputs
    GROUP BY cik, fiscal_year, fiscal_quarter, period_end, metric_code
    HAVING COUNT(*) > 1
) duplicates
UNION ALL
SELECT 'quarterly_growth_metrics', COUNT(*)
FROM (
    SELECT cik, fiscal_year, fiscal_quarter, period_end, metric_code
    FROM quarterly_growth_metrics
    GROUP BY cik, fiscal_year, fiscal_quarter, period_end, metric_code
    HAVING COUNT(*) > 1
) duplicates
UNION ALL
SELECT 'annual_financial_trends', COUNT(*)
FROM (
    SELECT cik, fiscal_year, metric_code, data_type, unit
    FROM annual_financial_trends
    GROUP BY cik, fiscal_year, metric_code, data_type, unit
    HAVING COUNT(*) > 1
) duplicates
UNION ALL
SELECT 'financial_time_series_inputs', COUNT(*)
FROM (
    SELECT cik, fiscal_year, fiscal_quarter, period_end, metric_code, unit
    FROM financial_time_series_inputs
    GROUP BY cik, fiscal_year, fiscal_quarter, period_end, metric_code, unit
    HAVING COUNT(*) > 1
) duplicates
ORDER BY view_name;

SELECT COUNT(*) FILTER (
           WHERE revenue IS NOT NULL AND operating_income IS NOT NULL
                         AND revenue_unit = operating_income_unit AND revenue <> 0
             AND operating_margin_pct IS NULL
       ) AS unexplained_operating_margin_nulls,
       COUNT(*) FILTER (
           WHERE revenue IS NOT NULL AND net_income IS NOT NULL
                         AND revenue_unit = net_income_unit AND revenue <> 0
             AND net_margin_pct IS NULL
       ) AS unexplained_net_margin_nulls
FROM company_period_kpi_comparison;

SELECT metric_code,
       COUNT(*) AS rows,
       COUNT(*) FILTER (WHERE previous_fiscal_quarter_value IS NULL) AS missing_qoq_baseline,
       COUNT(*) FILTER (WHERE same_fiscal_quarter_prior_year_value IS NULL) AS missing_yoy_baseline,
       COUNT(*) FILTER (
           WHERE previous_fiscal_quarter_value IS NOT NULL
             AND previous_fiscal_quarter_value <> 0
             AND change_pct_of_previous_quarter_magnitude IS NULL
       ) AS unexplained_qoq_rate_nulls,
       COUNT(*) FILTER (
           WHERE same_fiscal_quarter_prior_year_value IS NOT NULL
             AND same_fiscal_quarter_prior_year_value <> 0
             AND change_pct_of_prior_year_magnitude IS NULL
       ) AS unexplained_yoy_rate_nulls
FROM financial_variance_inputs
GROUP BY metric_code
ORDER BY metric_code;

SELECT COUNT(*) FILTER (WHERE is_complete_fiscal_year_flow) AS complete_flow_year_rows,
       MAX(observed_flow_quarters) AS maximum_observed_flow_quarters,
       COUNT(*) FILTER (
           WHERE data_type = 'INSTANT' AND fiscal_year_end_instant_value IS NOT NULL
       ) AS year_end_instant_rows
FROM annual_financial_trends;

SELECT company, cik, fiscal_year, fiscal_quarter, period_end,
       revenue, operating_income, net_income,
       operating_margin_pct, net_margin_pct,
       total_assets, total_liabilities, cash
FROM company_period_kpi_comparison
WHERE cik = '320193' AND fiscal_year = 2025 AND fiscal_quarter = 'Q2';

SELECT metric_code, actual_value, previous_fiscal_quarter_value,
       variance_from_previous_quarter,
       change_pct_of_previous_quarter_magnitude,
       same_fiscal_quarter_prior_year_value,
       variance_from_prior_year,
       change_pct_of_prior_year_magnitude
FROM financial_variance_inputs
WHERE cik = '320193' AND fiscal_year = 2025 AND fiscal_quarter = 'Q2'
ORDER BY metric_code;

SELECT metric_code, observed_flow_quarters, observed_flow_sum,
       complete_fiscal_year_flow, is_complete_fiscal_year_flow,
       fiscal_year_end_instant_value, fiscal_year_end_period_end
FROM annual_financial_trends
WHERE cik = '320193' AND fiscal_year = 2025 AND unit = 'USD'
ORDER BY data_type, metric_code;

SELECT COUNT(*) AS observations,
       COUNT(*) FILTER (WHERE value IS NULL) AS null_values,
       COUNT(*) FILTER (WHERE prior_observation_count = 0) AS observations_without_history
FROM financial_time_series_inputs;