# Recovery checklist

## Recovery authority

Use the actual local filesystem, generated artifacts, and live PostgreSQL state. Do not rely on prior chat state.

## Local recovery chain

1. Read `PROJECT_STATE.md`, `PROJECT_CHANGELOG.md`, and `project_state.json`.
2. Confirm the latest P5 counts in `data/quality/p5_summary.json`.
3. Review `docs/DATA_QUALITY_VALIDATION.md` and `docs/NVIDIA_PERIOD_MAPPING_DECISION.md` for the chronology-validator resolution.
4. Inspect P4 inputs and generated P6 files in `data/analytics/`.
5. Review `docs/AI_ERA_ANALYSIS.md`, `finsight/analytics/ai_era.py`, `finsight/p6.py`, and `tests/test_ai_era_analysis.py`.
6. Inspect live PostgreSQL only if a later task explicitly requires it; P6 reads P4 CSVs and makes no database changes.
7. Run the P7 dashboard with `streamlit run app.py`; its read-only data loading and focused tests are in `finsight/dashboard_data.py` and `tests/test_dashboard_data.py`.

## Verified current state

- P2 = COMPLETE
- P3 = COMPLETE
- P4 = COMPLETE
- P5 = COMPLETE / PASS (33 PASS, 11 EXPECTED SPARSITY, 0 WARNING, 0 FAILURE)
- P6 = COMPLETE / descriptive analysis, tested and generated
- P6 data window = actual `period_end` from 2023-01-01 through 2026-06-30; all 12 companies retained
- P7 = COMPLETE / nine-page Streamlit UI/UX redesign validated; it reads existing P4/P6 outputs and P5 reports without database access
- Grouped navigation, persistent light/dark theme, page-level company filters, and global actual-date filtering are implemented
- Second UI/UX pass: fixed-width sidebar, centered max-width page grid, compact top bar, aligned KPI cards, and bordered chart panels; date controls are local to analysis pages
- Dashboard filter range includes available observations through 2026-05-31; chronology uses actual `period_end`
- Light/dark chart surfaces and Financial Performance tabs were checked in the browser; desktop and 390x844 Home screenshots were inspected with no horizontal overflow
- Current layout preview is running at `http://localhost:8502`
- Latest second-pass validation: 13 focused tests passed; P2-P6 artifacts remain frozen and P6 hashes are unchanged
- No budget or synthetic operational data file is present; the dashboard discloses that budget-vs-actual reporting is unavailable
- Forecasting, anomaly detection, and scenario analysis = NOT STARTED

## Do not do during takeover or re-entry

- Do not alter P2/P3/P4 data or rebuild the database as part of P6.
- Do not relabel SEC periods, synthesize Q4 flow values, fill missing metrics, or use `fiscal_year` as a universal chronology key.
- Do not claim AI causation from these descriptive outputs.
- Keep P2-P6 source, database, and generated CSVs frozen while working on presentation changes.
- Do not start forecasting, anomaly detection, or other new milestones without a new explicit request.
- Do not record credentials or `.env` contents.

## Minimum evidence to inspect on entry

- `data/quality/p5_summary.json` and `data/quality/p5_findings.csv`
- `data/analytics/company_kpi_observations.csv` and `company_period_kpis.csv`
- The four `data/analytics/ai_era_*.csv` outputs
- `docs/AI_ERA_ANALYSIS.md`
- `finsight/analytics/ai_era.py` and `tests/test_ai_era_analysis.py`

## Sensitive information handling

- Never record raw PostgreSQL passwords or `.env` contents in project docs.
- Keep any credentials in local environment variables only.
