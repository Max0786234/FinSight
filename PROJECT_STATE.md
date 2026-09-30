# FinSight project state

## Project identity

- Project: FinSight
- Purpose: SEC XBRL financial intelligence, normalized financial metrics, SQL/Python analytics, data-quality validation, and descriptive AI-era financial analysis.
- Current directory: project root
- Architecture: SEC raw source folders -> XBRL normalization -> PostgreSQL -> SQL analytics -> Pandas KPI outputs -> P5 quality validation -> P6 descriptive analysis.

## Verified milestone status

- P2: COMPLETE. PostgreSQL contains 12 companies, 168 financial periods, and 1,151 financial facts across nine metrics; no duplicate company-period-metric keys or Q4 flow facts.
- P3: COMPLETE. PostgreSQL analytics views are present and were read by the P4/P5 validations.
- P4: COMPLETE. Ten existing CSV outputs remain validated against live P3 views.
- P5: COMPLETE / PASS. Latest full run on 2026-09-30: 33 PASS, 11 EXPECTED SPARSITY, 0 WARNING, 0 FAILURE.
- P6: COMPLETE. Reproducible descriptive analysis uses existing P4 actuals and margins for all 12 companies. Four outputs were generated and reconciled; the complete project suite passed.
- P7: COMPLETE. The second P7 UI/UX pass establishes a fixed navigation rail, centered page grid, compact top bar, page-local filters, aligned KPI cards, and consistent chart panels across nine pages. Focused dashboard tests passed (13); routes, filters, theme state, and layouts render successfully.

## P5 chronology resolution

- NVIDIA CIK `1045810` exposed an invalid assumption that `fiscal_year * 4 + quarter_number` is a universal chronological index.
- P5 now orders each company's periods by actual `period_end`; raw SEC labels and normalized data remain unchanged.
- Focused P5 tests passed (5); the complete audit passed with zero failures. See `docs/NVIDIA_PERIOD_MAPPING_DECISION.md` and `docs/DATA_QUALITY_VALIDATION.md`.

## P6 scope and evidence

- Observation window: actual `period_end` from 2023-01-01 through 2026-06-30, inclusive. All 12 candidate companies are retained; 159 company-period rows span 2023-01-31 through 2026-05-31.
- Inputs: `data/analytics/company_kpi_observations.csv` and `company_period_kpis.csv`. P6 does not connect to PostgreSQL or modify P2-P5.
- Outputs: `ai_era_company_trajectories.csv` (159 rows), `ai_era_growth_analysis.csv` (1,272), `ai_era_profitability_analysis.csv` (159), and `ai_era_cross_company_summary.csv` (8 metrics), under `data/analytics/`.
- Exact comparison check: 681 in-window P4 flow observations matched P6 trajectory values. Output keys are unique; Q4 flow values are absent; missing values remain missing.
- Focused P6 tests: 4 passed. Full suite: 34 passed, 12 existing Pandas warnings. Fresh P5 audit: 33 PASS, 11 EXPECTED SPARSITY, 0 WARNING, 0 FAILURE.
- Scope, definitions, caveats, and interpretation boundaries are in `docs/AI_ERA_ANALYSIS.md`.

## P7 dashboard evidence

- Run the dashboard with `streamlit run app.py` from the project root. `main.py` remains the SEC inspection CLI.
- The nine pages are Home, Company Analysis, Financial Performance, Cash Flow, AI-Era Analysis, Data Explorer, Data Quality, Methodology, and About FinSight.
- The dashboard reads existing P4/P6 CSVs and P5 quality reports. It does not connect to PostgreSQL, regenerate analytics, or change source values.
- Grouped page navigation, page-specific company controls, the global actual `period_end` filter, and persistent light/dark themes are implemented. The filter spans available artifacts through 2026-05-31.
- The current workspace contains no budget or synthetic operational dataset. The Budget vs Actual tab discloses this and presents only prior-period SEC actual comparisons.
- Focused dashboard tests: 12 passed. Syntax and Pylance checks passed. AppTest rendered all nine destinations and exercised theme, company, and date controls; the live browser confirmed light/dark chart surfaces and Financial Performance tabs.
- At a 390px viewport, the Home page has no horizontal overflow. The current layout preview is available at `http://localhost:8502`.
- All four P6 CSV SHA-256 hashes match the pre-redesign values; P2-P6 logic, database, and analytics artifacts remain unchanged.
- Second layout pass: centered 1,340px desktop canvas, approximately 258px sidebar, top-bar breadcrumb/theme toggle, page-local date filters, reusable fixed-height chart panels, and 8/4 plus 6/6 analysis grids. Methodology uses a vertical stage layout.
- Second-pass focused tests: 13 passed; syntax and Pylance checks passed. Desktop and 390x844 Home screenshots were inspected; all other routes were exercised through AppTest. Mobile Home showed no horizontal overflow.

## Boundaries and next milestone

- P6 is descriptive and does not establish AI causation or statistical significance.
- PostgreSQL data/schema, SEC source files, P2 normalization, P3 views, and P4 logic were not changed for P6.
- P7 Dashboard is COMPLETE. Forecasting, anomaly detection, and scenario analysis remain NOT STARTED and require separate authorization.

## Recovery notes

- Use the actual local filesystem, P5 artifacts, P4 exports, and live PostgreSQL as evidence. Do not rely on historical handoff entries where they conflict with the later verified chronology correction.
- No Git history is required. No credential values or `.env` contents are recorded.

## Data and evidence references

- `data/quality/p5_summary.json`, `data/quality/p5_findings.csv`, `data/quality/period_chronology_issues.csv`
- `data/analytics/` P4 and P6 outputs
- `finsight/analytics/ai_era.py`, `finsight/p6.py`
- `docs/AI_ERA_ANALYSIS.md`, `docs/DATA_QUALITY_VALIDATION.md`, `docs/NVIDIA_PERIOD_MAPPING_DECISION.md`
- `tests/test_ai_era_analysis.py`, `tests/test_data_quality.py`, `tests/test_kpi_analysis.py`
