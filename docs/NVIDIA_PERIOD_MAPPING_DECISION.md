# NVIDIA period mapping decision note

## Problem

An earlier version of the P5 validator flagged NVIDIA CIK 1045810 because it assumed that the order of periods could be tested by a synthetic sequence based on `fiscal_year * 4 + quarter_number`.

That assumption is invalid for NVIDIA.

## Raw SEC evidence

The raw SEC SUB files for NVIDIA show this chronology pattern:

| accession | form | filed | fy | fp | period | evidence |
| --- | --- | --- | --- | --- | --- | --- |
| `0001045810-23-000017` | 10-K | 2023-02-24 | 2022 | FY | 2023-01-31 | FY2022 annual filing ends 2023-01-31 |
| `0001045810-23-000093` | 10-Q | 2023-05-26 | 2024 | Q1 | 2023-04-30 | Q1 of the next fiscal year, filed after the previous annual
| `0001045810-24-000029` | 10-K | 2024-02-21 | 2023 | FY | 2024-01-31 | FY2023 annual filing ends 2024-01-31 |
| `0001045810-24-000124` | 10-Q | 2024-05-29 | 2025 | Q1 | 2024-04-30 | Q1 of the next fiscal year |
| `0001045810-25-000023` | 10-K | 2025-02-26 | 2024 | FY | 2025-01-31 | FY2024 annual filing ends 2025-01-31 |
| `0001045810-25-000116` | 10-Q | 2025-05-28 | 2026 | Q1 | 2025-04-30 | Q1 of the next fiscal year |

The dates are chronological when sorted by `period_end`, but the `fiscal_year` labels are not monotonic in a simple four-quarter sequence.

## Current behavior

P2 stores:

- `fiscal_year` from raw SEC `fy`
- `fiscal_quarter` from raw SEC `fp` (`Q1`, `Q2`, `Q3`, or `FY` mapped to `Q4` in the normalized logic)
- `period_end` from raw SEC `period`

The live normalized rows for NVIDIA currently include:

- 2022 FY / 2023-01-31
- 2024 Q1 / 2023-04-30
- 2024 Q2 / 2023-07-31
- 2024 Q3 / 2023-10-31
- 2023 FY / 2024-01-31
- 2025 Q1 / 2024-04-30
- ...

This is consistent with the raw SEC data, but it is not consistent with a validator that expects `fiscal_year` to stand in as a linear chronological index.

## Root cause

The former chronology validation in `finsight/quality/data_quality.py` used:

- `quarter_number` from `fiscal_quarter`
- `quarter_index = fiscal_year * 4 + quarter_number`

This treated `fiscal_year` as a true ordinal time key. That is not reliable for NVIDIA because the company’s fiscal year ends in January, and SEC annual and interim filings follow a fiscal-year calendar rather than a strict calendar-year sequence.

## Proposed rule

The defensible rule is:

1. Preserve the raw SEC `fy` and `fp` labels in P2 exactly as reported.
2. Treat `period_end` as the authoritative chronology key for time-based comparisons.
3. For temporal analyses, sort by `period_end`, not by `fiscal_year` plus `fiscal_quarter`.
4. For any annual-vs-quarter comparison, keep the raw SEC fiscal labels as metadata and do not force synthetic normalization to create a monotonic fiscal index.

This is a rule change for validation/time-series logic, not a rewrite of the underlying SEC-normalized values.

## Why this rule is justified

- The raw SEC metadata itself shows the pattern.
- Other companies in the dataset do not show the same issue because their fiscal calendars are aligned to a more straightforward year-over-year quarter sequence.
- NVIDIA is a special case because of its January year-end and the ordering of annual and interim filings.
- The evidence does not support silently relabeling or moving stored dates.

## Affected rows

Only the chronology check for NVIDIA is affected. The stored P2 rows are consistent with the raw SEC reported values; the issue is the ordering rule used by the validator.

## Verified resolution and downstream impact

- The P5 validator now orders each company's periods by actual `period_end` and checks increasing dates; it no longer uses the synthetic fiscal index.
- The current P5 audit passes with 38 PASS, 11 EXPECTED SPARSITY, 0 WARNING, and 0 FAILURE.
- No P2, PostgreSQL, raw SEC source, P3, or P4 data or logic was changed to resolve the chronology finding.
- P6 and other temporal analyses must order periods by `period_end`, not `fiscal_year`, when analyzing NVIDIA.

## Validation evidence

- NVIDIA periods are strictly increasing when sorted by `period_end`.
- P5 reports no chronology anomalies and no duplicate period keys.
- Raw-source reconciliation passes, and P4 outputs remain reconciled against the live P3 views.
- The P5 chronology regression verifies a non-calendar fiscal-year sequence without changing raw or normalized labels.

## Boundary

No database change or P2 rewrite is required. Preserve the reported fiscal labels and source values; retain actual `period_end` as the temporal ordering rule. Do not reintroduce the synthetic fiscal-year index in P5 or downstream time-series analysis.

## SQL views

The same rule applies to the comparison views. `financial_time_series_inputs` and
`financial_variance_inputs` order by `period_end` with day-tolerance windows (migration `0002`);
ordering by `fiscal_year * 4 + quarter` would give NVIDIA 6 look-ahead, 3 stale and 6 missing
instant baselines. SEC labels are still stored and displayed as reported. Synthetic tests reproduce
NVIDIA's calendar (`tests/sec_fixtures.py`, `JANUARY_CIK`) and fail on label-ordered SQL.
