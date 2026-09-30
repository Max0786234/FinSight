# Quarterly Financial Data Method

## Scope and observed SEC fields

The method uses `SUB` filing metadata (`cik`, `form`, `fy`, `fp`, `period`, `filed`, `adsh`) joined to `NUM` facts (`tag`, `version`, `ddate`, `qtrs`, `uom`, `segments`, `coreg`, `value`). The SEC data contains segment facts as well as issuer-wide facts; selecting by tag alone is unsafe. For the consolidated issuer series, retain rows with empty `segments` and `coreg`, and use `PRE` statement placement/labels to confirm a tag is the intended total rather than a component.

The validation sampled Apple (CIK 320193), Microsoft (789019), NVIDIA (1045810), and Alphabet (1652044). Their reported fiscal periods do not align uniformly with calendar quarters:

| Company | Filing | Fiscal period | Period end | Filed | Accession |
| --- | --- | --- | --- | --- | --- |
| Apple | 10-Q | FY2023 Q2 | 2023-03-31 | 2023-05-05 | `0000320193-23-000064` |
| Microsoft | 10-Q | FY2023 Q2 | 2022-12-31 | 2023-01-24 | `0001564590-23-000733` |
| NVIDIA | 10-Q | FY2024 Q2 | 2023-07-31 | 2023-08-28 | `0001045810-23-000175` |
| Alphabet | 10-Q | FY2023 Q2 | 2023-06-30 | 2023-07-26 | `0001652044-23-000070` |

Thus `fp` and the filing's `period` determine fiscal quarter/year and period end; calendar month arithmetic must not assign fiscal quarters.

## Duration semantics

- FLOW metrics are revenue, operating income, net income, operating cash flow, capex, and R&D. `qtrs=1` is a one-quarter duration (for Q1 it is also Q1 YTD); `qtrs=2` and `qtrs=3` are cumulative YTD durations when aligned with Q2/Q3 filings; `qtrs=4` is an annual duration. These facts must be joined to filing `fy`/`fp` and the fact `ddate`.
- INSTANT metrics are assets, liabilities, and cash. They are point-in-time facts, observed with `qtrs=0`; do not difference or sum them.
- For the quarterly series, use 10-Q/10-Q/A current-period facts for Q1-Q3. Keep an exact reported standalone `qtrs=1` fact when available. Exclude `qtrs=4` annual facts. Do not treat annual 10-K amounts as Q4; Q4 is unavailable until an explicitly validated annual-minus-nine-month derivation is added.

## When YTD subtraction is permitted

If a Q2/Q3 standalone flow fact is absent, derive it only when the current and prior YTD facts are consecutive quarters of the same fiscal year and match on CIK, exact tag, taxonomy `version`, unit, and consolidated scope (`segments`/`coreg` empty). Each fact date must equal its own filing's `period`; the current duration must equal its fiscal-quarter number (`qtrs=2` for Q2, `3` for Q3), and the previous duration must be one less. Otherwise mark the metric unavailable for that quarter. Use decimal arithmetic and preserve both accessions in `source_filing` with `calculation_method=ytd_difference`.

Real example, Apple FY2025 Q2 (10-Q, `fp=Q2`, `period=20250331`, filed 2025-05-02, accession `0000320193-25-000057`):

| Metric | Source filing | `ddate` | `qtrs` | `uom` | `tag` | `value` |
| --- | --- | --- | ---: | --- | --- | ---: |
| Revenue, Q1 YTD | `0000320193-25-000008` | 20241231 | 1 | USD | `RevenueFromContractWithCustomerExcludingAssessedTax` | 124,300,000,000 |
| Revenue, Q2 standalone | `0000320193-25-000057` | 20250331 | 1 | USD | `RevenueFromContractWithCustomerExcludingAssessedTax` | 95,359,000,000 |
| Revenue, Q2 YTD | `0000320193-25-000057` | 20250331 | 2 | USD | `RevenueFromContractWithCustomerExcludingAssessedTax` | 219,659,000,000 |
| Operating income, Q1 YTD | `0000320193-25-000008` | 20241231 | 1 | USD | `OperatingIncomeLoss` | 42,832,000,000 |
| Operating income, Q2 standalone | `0000320193-25-000057` | 20250331 | 1 | USD | `OperatingIncomeLoss` | 29,589,000,000 |
| Operating income, Q2 YTD | `0000320193-25-000057` | 20250331 | 2 | USD | `OperatingIncomeLoss` | 72,421,000,000 |
| Net income, Q1 YTD | `0000320193-25-000008` | 20241231 | 1 | USD | `NetIncomeLoss` | 36,330,000,000 |
| Net income, Q2 standalone | `0000320193-25-000057` | 20250331 | 1 | USD | `NetIncomeLoss` | 24,780,000,000 |
| Net income, Q2 YTD | `0000320193-25-000057` | 20250331 | 2 | USD | `NetIncomeLoss` | 61,110,000,000 |
| Operating cash flow, Q1 YTD | `0000320193-25-000008` | 20241231 | 1 | USD | `NetCashProvidedByUsedInOperatingActivities` | 29,935,000,000 |
| Operating cash flow, Q2 YTD | `0000320193-25-000057` | 20250331 | 2 | USD | `NetCashProvidedByUsedInOperatingActivities` | 53,887,000,000 |

The Q2 differences match the reported standalone values: revenue `219,659,000,000 - 124,300,000,000 = 95,359,000,000`; operating income `72,421,000,000 - 42,832,000,000 = 29,589,000,000`; net income `61,110,000,000 - 36,330,000,000 = 24,780,000,000`. For operating cash flow, the Q2 filing has no current-period `qtrs=1` fact; subtraction yields `53,887,000,000 - 29,935,000,000 = 23,952,000,000`. The direct standalone fact is preferred where reported; subtraction is supported by the matching filing structure here, not assumed for every tag or issuer.

An instant example from the same Apple Q2 filing is `Assets`, `ddate=20250331`, `qtrs=0`, `uom=USD`, `value=331,233,000,000`; it is not a duration and must not be differenced. The Apple FY2025 10-K (`0000320193-25-000079`) reports annual flow facts with `qtrs=4`; those are excluded from quarterly rows.

## Standardized row and duplicate policy

The standardized row carries `company`, `CIK`, `fiscal_year`, `fiscal_quarter`, `period_end`, `metric`, `value`, `unit`, `source_tag`, `taxonomy_version`, `source_adsh`, and `calculation_method`, plus source fact date/duration/value fields. Keep a direct fact's accession in `source_adsh`; for a derived fact, store current and preceding YTD accessions separated by `|` and preserve both raw source rows in `financial_fact_sources`.

Select the primary submission matching the requested CIK, fiscal year, fiscal period, form, and period end before looking at facts. Within one filing, collapse only repeated facts with the same identity (`adsh`, tag, version, date, duration, unit, segments, co-registrant) and same value; conflicting values are an error and must not be summed or arbitrarily selected. If multiple filings submit that same fiscal period, use the latest filed submission as the revision and retain its accession. Never sum segment facts to create a company total.