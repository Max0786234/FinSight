# P5 Data Quality Validation

## Run

Run `python -m finsight.pipeline --stages quality` (or `python -m finsight.p5_quality`) from the project root. The audit is read-only with respect to PostgreSQL and P2/P3/P4 logic. It reads live normalized tables and P3 views, checks current P4 CSVs, and streams the SEC NUM records referenced by `financial_fact_sources` for raw provenance reconciliation.

Reports are written under `data/quality/`:

- `p5_summary.json` gives overall status and counts by category.
- `p5_findings.csv` records every PASS, EXPECTED SPARSITY, WARNING, and FAILURE.
- `company_metric_coverage.csv` and `quarter_metric_coverage.csv` give observed/expected coverage without imputing facts.
- `period_chronology_issues.csv` lists chronology issues between consecutive periods (column `issue`), ordered by CIK and `period_end`.
- `raw_reconciliation_mismatches.csv` lists source facts not matching raw NUM.
- `p4_output_checks.csv` records export counts, identifiers, duplicate keys, and SQL/Pandas value comparisons for all 11 P4 CSVs.

## Rules

- The expected company set is the 12 CIK candidate list. Expected periods are the 10-Q/10-K periods the SEC SUB files contain for those companies: a period the source never filed is a FAILURE, a filed period missing from the database is a WARNING.
- Chronology uses actual `period_end` dates, never fiscal-year indices. For consecutive periods of a company: `period_end` must strictly increase (FAILURE), spacing must be 70–110 days (WARNING), and fiscal-quarter labels must advance Q1→Q2→Q3→Q4→Q1 (FAILURE).
- An incomplete metric/period cell is EXPECTED SPARSITY if no normalized fact exists for it. This includes all Q4 flow cells, sparse CapEx/OCF/R&D/liability facts, and missing comparison baselines. Values are never filled or synthesized.
- Negative operating income, net income, and operating cash flow are allowed. Negative revenue, CapEx, R&D, assets, liabilities, or cash are flagged for review rather than silently coerced.
- Direct source facts must agree with their raw NUM value and metadata. `ytd_difference` facts must have exactly one current and one prior source row, matching tag/version/unit, correct consecutive durations, earlier prior date, and value equal to current YTD minus prior YTD.
- KPI margins, growth/variance arithmetic, annual-flow completeness, and P4 CSV values are checked against the P3 views. P4 NULLs must match SQL NULLs.
- `financial_ratios` must have one row per fiscal period, and every ratio must equal an independent `Decimal` recomputation from the stored facts.
- Raw NUM mismatches are reported with both `raw_value` and `persisted_value`. On PostgreSQL the audit reads in one `REPEATABLE READ` read-only snapshot.
- A FAILURE indicates a structural or reconciliation defect that blocks downstream analysis. EXPECTED SPARSITY is a disclosed source limitation, not a failure. WARNING is for unusual but non-conclusive cases such as unexpected signs or unfamiliar units.

The annual SEC `fy` field may not align with calendar year or the fiscal-year-end year for every issuer. It remains a reported label; the validator uses actual `period_end` ordering and does not silently relabel periods.

## Verified P5 Result

The current run on the real SEC data completes with **38 PASS, 11 EXPECTED SPARSITY, 0 WARNING, and 0 FAILURE** (49 findings); the reports are in `data/quality/`.

All 12 candidate companies and 168 fiscal periods passed structural checks (168 expected from the SEC source, 168 present). Every distinct persisted source fact reconciled to raw SEC NUM; all 11 P4 CSVs matched the live P3-derived outputs; all 168 ratio rows matched the independent recomputation. No Q4 flow values were synthesized. Expected sparsity remains disclosed, including the 264 unavailable company-period/flow combinations and sparse CapEx, operating cash flow, R&D, and liability facts.

The NVIDIA CIK `1045810` chronology finding was a validator defect: fiscal-year labels were treated as a universal ordinal. P5 now sorts periods by actual `period_end` within CIK. Raw SEC metadata, P2 normalization, PostgreSQL facts/schema, and P3/P4 logic were not changed to resolve it. The raw SEC values remain intact and chronology passes under the date-based rule.

P6 uses all 12 companies, preserves the P5 sparsity policy, and orders temporal comparisons by actual `period_end`.
