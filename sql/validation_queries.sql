-- Compare source NUM value(s), normalized value, and persisted database value.
-- financial_fact_sources contains the exact consolidated SEC NUM rows used by the normalizer.
-- Bind values: cik, fiscal_year, fiscal_quarter, period_end, and metric_code.
SELECT p.cik,
       p.fiscal_year,
       p.fiscal_quarter,
       p.period_end,
       f.metric_code,
       f.source_tag,
       f.taxonomy_version,
       f.source_adsh,
       f.calculation_method,
       current_source.source_adsh AS raw_current_adsh,
       current_source.ddate AS raw_current_ddate,
       current_source.qtrs AS raw_current_qtrs,
       current_source.unit AS raw_current_unit,
       current_source.value AS raw_current_value,
       prior_source.source_adsh AS raw_prior_adsh,
       prior_source.ddate AS raw_prior_ddate,
       prior_source.qtrs AS raw_prior_qtrs,
       prior_source.value AS raw_prior_ytd_value,
       CASE
           WHEN f.calculation_method = 'ytd_difference'
               THEN current_source.value - prior_source.value
           ELSE current_source.value
       END AS recomputed_normalized_value,
       f.value AS database_value,
       f.value = f.source_value - coalesce(f.prior_source_value, 0)
           AS database_matches_normalized_dataset,
       f.value = CASE
           WHEN f.calculation_method = 'ytd_difference'
               THEN current_source.value - prior_source.value
           ELSE current_source.value
       END AS database_matches_source_calculation
FROM financial_facts f
JOIN financial_periods p ON p.id = f.financial_period_id
JOIN financial_fact_sources current_source
  ON current_source.financial_fact_id = f.id
 AND current_source.source_role IN ('standalone', 'current_ytd', 'instant')
LEFT JOIN financial_fact_sources prior_source
  ON prior_source.financial_fact_id = f.id
 AND prior_source.source_role = 'prior_ytd'
WHERE p.cik = :cik
  AND p.fiscal_year = :fiscal_year
  AND p.fiscal_quarter = :fiscal_quarter
    AND p.period_end = :period_end
  AND f.metric_code = :metric_code;

-- Inspect the raw NUM source rows and their links to the standardized value.
SELECT s.source_adsh, s.source_tag, s.taxonomy_version, s.ddate, s.qtrs,
             s.unit, s.value AS raw_num_value, s.source_role,
             f.value AS normalized_database_value, f.calculation_method
FROM financial_fact_sources s
JOIN financial_facts f ON f.id = s.financial_fact_id
WHERE s.source_adsh = :adsh
    AND s.source_tag = :tag
ORDER BY s.ddate, s.qtrs, s.source_role;