# Project changelog

**Current checkpoint:** P2-P7 are complete, P5 is clean (33 PASS, 11 EXPECTED SPARSITY, 0 WARNING, 0 FAILURE), and the redesigned dashboard is available with `streamlit run app.py`. The takeover and NVIDIA entries below are historical records; their pre-fix P5 failure and P6-not-started statements describe the state at those earlier checkpoints and are not current status.

## 2026-09-30 — P7 professional layout pass

- Reworked the nine-page P7 interface around a compact navigation rail, breadcrumb/theme top bar, centered max-width canvas, local analysis filters, equal KPI cards, and reusable framed chart panels.
- Aligned Company Analysis, Financial Performance, Cash Flow, AI-Era, Data Explorer, and Data Quality into deliberate 8/4 and 6/6 grids; Methodology now uses a vertical architecture sequence.
- Kept P2-P6 data loading and calculations unchanged. P6 margin deltas use existing percentage-point fields; all four required P6 CSV hashes remain unchanged.
- Focused dashboard suite: 13 passed. Syntax/Pylance checks passed. Desktop and 390x844 Home screenshots were inspected; all other routes were rendered through AppTest. Home showed no horizontal overflow at 390px.
- Current layout preview: `http://localhost:8502`.

## 2026-09-30 — P7 product UI/UX redesign completed

- Reorganized FinSight into nine product pages: Home, Company Analysis, Financial Performance, Cash Flow, AI-Era Analysis, Data Explorer, Data Quality, Methodology, and About FinSight.
- Added grouped working navigation, compact data coverage context, page-level company filters, a global actual-date range, and a session-persistent light/dark theme for app chrome, charts, and tables.
- Added source exploration, milestone/methodology context, P5 validation categories, and plain-language analytical explanations while preserving the existing cached data loader.
- AI-era content remains descriptive; no budget dataset is present, so the Budget vs Actual tab explicitly shows historical SEC actual comparisons only.
- Focused dashboard tests: 12 passed. `py_compile` and Pylance checks passed. AppTest rendered all nine destinations and checked both themes and core filters. Live browser checks covered all routes, Financial Performance tabs, matching light/dark chart surfaces, and a 390px Home viewport with no horizontal overflow.
- Confirmed all four P6 CSV hashes remain unchanged. P2-P6 source logic, data artifacts, and PostgreSQL were not modified/accessed.

## 2026-09-30 — P7 Streamlit dashboard completed

- Added `app.py` and `finsight/dashboard_data.py` as a read-only presentation layer over existing P4/P6 analytics and P5 quality artifacts; `main.py` was left unchanged.
- Implemented Executive Overview, Company Performance, Revenue & Profitability, Budget vs Actual, Cash Flow, AI-Era Analysis, and Data Quality sections with company/date filters.
- Period ordering and global date bounds use actual `period_end`, including the latest P6 trajectory date (2026-05-31); missing values remain unavailable.
- No budget or synthetic operational dataset exists in the workspace. The Budget vs Actual section states this and shows only SEC actual-to-prior-actual comparisons without favorable/unfavorable claims.
- Focused dashboard tests: 7 passed. Syntax checks passed. Streamlit AppTest rendered all seven sections and verified company/date filtering; the app started successfully at `http://localhost:8501`.
- P2-P6 source code and generated analytics were not changed. No PostgreSQL connection or writes were made.

## 2026-09-30 — P6 AI-era analysis completed

- Implemented `finsight.analytics.ai_era` and the `py -m finsight.p6` command using the existing P4 observation and KPI CSVs; no PostgreSQL, P2, P3, or P4 changes were made.
- Defined the inclusive observation window by actual `period_end` (2023-01-01 through 2026-06-30) and retained all 12 candidate companies.
- Generated four outputs under `data/analytics/`: 159 company-period trajectories, 1,272 metric-period comparison rows, 159 profitability rows, and an eight-metric cross-company summary.
- Validated all 681 in-window flow values against P4 inputs; confirmed unique keys, preserved nulls, and no Q4 flow values.
- Added `docs/AI_ERA_ANALYSIS.md`; updated P5/NVIDIA and recovery documentation to reflect the verified date-based chronology correction and clean P5 result.
- Focused P6 tests: 4 passed. Full test suite: 34 passed with 12 existing Pandas warnings. Fresh P5 audit: 33 PASS, 11 EXPECTED SPARSITY, 0 WARNING, 0 FAILURE.
- P6 is descriptive only; no causal claim is made. Forecasting, anomaly detection, and dashboard milestones remain unstarted.

## 2026-09-30 — takeover / state reconstruction

- Audited the live project filesystem, validation artifacts, and PostgreSQL state.
- Confirmed the current project state is: P2 COMPLETE, P3 COMPLETE, P4 COMPLETE, P5 COMPLETE WITH ONE FAILURE, P6 NOT STARTED.
- Confirmed the single P5 failure is the NVIDIA fiscal-period chronology issue (CIK 1045810).
- Confirmed the project is not clean because the existing failure remains intentionally unresolved.
- Confirmed the state-recovery files were missing and were created from the local evidence only.

## 2026-09-30 — NVIDIA investigation

- Inspected the raw SEC SUB rows for NVIDIA and found that the apparent chronology issue arises from the SEC `fy`/`fp` semantics, not from a database write or silent relabeling.
- The key conflicting sequence is:
  - `0001045810-23-000017`: `fy=2022`, `fp=FY`, `period=20230131`
  - `0001045810-23-000093`: `fy=2024`, `fp=Q1`, `period=20230430`
  - `0001045810-24-000029`: `fy=2023`, `fp=FY`, `period=20240131`
- This pattern indicates that `fiscal_year` is not a valid chronological index for NVIDIA. The rule in the P5 chronology validator is applying a wrong assumption, not a wrong SEC filing.
- No database rows, P2 logic, or P3/P4 outputs were changed during this investigation.

## Earlier verified project milestones

- P2: built normalized SEC/XBRL data and PostgreSQL schema; live database verified with 12 companies and 168 periods.
- P3: added SQL views for revenue, margins, growth, cash flow, CapEx, R&D, and comparison inputs.
- P4: built Pandas KPI outputs to `data/analytics/` using live P3 views without recomputing SQL values.
- P5: executed a read-only quality audit; the only failure is the NVIDIA chronology problem, with expected sparsity tracked separately.

## Current blocker

- NVIDIA issue remains unresolved and blocks any P6 time-series comparison by default.
- This is a data-source chronology question, not an implementation bug or a database-write issue.

## Next safe action

- Perform a source-focused NVIDIA period-mapping investigation.
- Do not implement P6 or any data fix as part of this takeover.
