CREATE OR REPLACE VIEW quarterly_revenue AS
SELECT c.company, p.cik, p.fiscal_year, p.fiscal_quarter, p.period_end,
       f.value, f.unit, f.source_tag, f.source_adsh, f.calculation_method
FROM financial_facts f
JOIN financial_periods p ON p.id = f.financial_period_id
JOIN companies c ON c.cik = p.cik
WHERE f.metric_code = 'REVENUE' AND f.data_type = 'FLOW' AND p.fiscal_quarter <> 'Q4';

CREATE OR REPLACE VIEW quarterly_operating_income AS
SELECT c.company, p.cik, p.fiscal_year, p.fiscal_quarter, p.period_end,
       f.value, f.unit, f.source_tag, f.source_adsh, f.calculation_method
FROM financial_facts f
JOIN financial_periods p ON p.id = f.financial_period_id
JOIN companies c ON c.cik = p.cik
WHERE f.metric_code = 'OPERATING_INCOME' AND f.data_type = 'FLOW' AND p.fiscal_quarter <> 'Q4';

CREATE OR REPLACE VIEW quarterly_net_income AS
SELECT c.company, p.cik, p.fiscal_year, p.fiscal_quarter, p.period_end,
       f.value, f.unit, f.source_tag, f.source_adsh, f.calculation_method
FROM financial_facts f
JOIN financial_periods p ON p.id = f.financial_period_id
JOIN companies c ON c.cik = p.cik
WHERE f.metric_code = 'NET_INCOME' AND f.data_type = 'FLOW' AND p.fiscal_quarter <> 'Q4';

CREATE OR REPLACE VIEW quarterly_cash_flow AS
SELECT c.company, p.cik, p.fiscal_year, p.fiscal_quarter, p.period_end,
       f.value, f.unit, f.source_tag, f.source_adsh, f.calculation_method
FROM financial_facts f
JOIN financial_periods p ON p.id = f.financial_period_id
JOIN companies c ON c.cik = p.cik
WHERE f.metric_code = 'OPERATING_CASH_FLOW' AND f.data_type = 'FLOW' AND p.fiscal_quarter <> 'Q4';

CREATE OR REPLACE VIEW assets_liabilities_cash AS
SELECT c.company, p.cik, p.fiscal_year, p.fiscal_quarter, p.period_end,
       f.metric_code, f.value, f.unit, f.source_tag, f.source_adsh
FROM financial_facts f
JOIN financial_periods p ON p.id = f.financial_period_id
JOIN companies c ON c.cik = p.cik
WHERE f.metric_code IN ('TOTAL_ASSETS', 'TOTAL_LIABILITIES', 'CASH') AND f.data_type = 'INSTANT';

CREATE OR REPLACE VIEW company_period_financial_metrics AS
SELECT c.company, p.cik, p.fiscal_year, p.fiscal_quarter, p.period_end,
       m.metric_code, m.description, f.data_type, f.value, f.unit,
       f.source_tag, f.taxonomy_version, f.source_adsh, f.calculation_method
FROM financial_facts f
JOIN financial_periods p ON p.id = f.financial_period_id
JOIN companies c ON c.cik = p.cik
JOIN financial_metrics m ON m.metric_code = f.metric_code;