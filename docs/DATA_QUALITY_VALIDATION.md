# P5 Data Quality Validation

## Run

Run `python -m finsight.p5_quality` from the project root. The audit is read-only with respect to PostgreSQL and P2/P3/P4 logic. It reads live normalized tables and P3 views, checks current P4 CSVs, and streams the SEC NUM records referenced by `financial_fact_sources` for raw provenance reconciliation.

Reports are written under `data/quality/`:

- `p5_summary.json` gives overall status and counts by category.
- `p5_findings.csv` records every PASS, EXPECTED SPARSITY, WARNING, and FAILURE.
- `company_metric_coverage.csv` and `quarter_metric_coverage.csv` give observed/expected coverage without imputing facts.
- `period_chronology_issues.csv` lists duplicate or non-increasing actual period-end transitions, ordered by CIK and `period_end`.
- `raw_reconciliation_mismatches.csv` lists source facts not matching raw NUM.
- `p4_output_checks.csv` records export counts, identifiers, duplicate keys, and SQL/Pandas value comparisons.

## Rules

- The expected company set is the existing 12 CIK candidate list. The expected period window is the 14 downloaded SEC quarter datasets, represented as 14 fiscal periods per company; chronology is ordered and checked using actual `period_end` dates, not synthetic fiscal-year indices.
- An incomplete metric/period cell is EXPECTED SPARSITY if no normalized fact exists for it. This includes all Q4 flow cells, sparse CapEx/OCF/R&D/liability facts, and missing comparison baselines. Values are never filled or synthesized.
- Negative operating income, net income, and operating cash flow are allowed. Negative revenue, CapEx, R&D, assets, liabilities, or cash are flagged for review rather than silently coerced.
- Direct source facts must agree with their raw NUM value and metadata. `ytd_difference` facts must have exactly one current and one prior source row, matching tag/version/unit, correct consecutive durations, earlier prior date, and value equal to current YTD minus prior YTD.
- KPI margins, growth/variance arithmetic, annual-flow completeness, and P4 CSV values are checked against the P3 views. P4 NULLs must match SQL NULLs.
- A FAILURE indicates a structural or reconciliation defect that blocks downstream analysis. EXPECTED SPARSITY is a disclosed source limitation, not a failure. WARNING is for unusual but non-conclusive cases such as unexpected signs or unfamiliar units.

The annual SEC `fy` field may not align with calendar year or the fiscal-year-end year for every issuer. It remains a reported label; the validator uses actual `period_end` ordering and does not silently relabel periods.

## Verified P5 Result

The complete live run on 2026-09-30 completed with **33 PASS, 11 EXPECTED SPARSITY, 0 WARNING, and 0 FAILURE** (44 findings). The focused chronology/data-quality tests passed (5 tests). The CLI exits successfully and reports are written under `data/quality/`.

All 12 candidate companies and 168 fiscal periods passed structural checks. The 1,177 distinct persisted source facts reconciled to raw SEC NUM; all 10 P4 CSVs matched the live P3-derived outputs. No Q4 flow values were synthesized. Expected sparsity remains disclosed, including the 264 unavailable company-period/flow combinations and sparse CapEx, operating cash flow, R&D, and liability facts.

The NVIDIA CIK `1045810` chronology finding was a validator defect: fiscal-year labels were treated as a universal ordinal. P5 now sorts periods by actual `period_end` within CIK. Raw SEC metadata, P2 normalization, PostgreSQL facts/schema, and P3/P4 logic were not changed to resolve it. The raw SEC values remain intact and chronology passes under the date-based rule.

P6 may use all 12 companies. It must preserve the existing P5 sparsity policy and order temporal comparisons by actual `period_end`; it must not treat `fiscal_year` as a universal chronology key.