# FinSight

FinSight is a financial intelligence and operations analytics platform that transforms public SEC XBRL filings into standardized quarterly company financial data and interactive analytical views.

## Project overview

Public-company filings provide detailed financial statements, but company fiscal calendars, concept tags, and source coverage vary. FinSight makes the data easier to inspect by preserving filing provenance, applying controlled concept mappings, validating normalized observations, and presenting existing SQL/Python analytics through a focused Streamlit dashboard.

The project is built for financial analysis and engineering demonstration. It is not a trading system, forecasting product, investment recommendation service, or source of private company information.

## What you can analyze

- Revenue, operating income, net income, and operating/net margins
- Operating cash flow, capital expenditures, R&D, cash, assets, and liabilities where available
- Existing quarter-over-quarter and year-over-year comparisons
- Company-level financial trajectories ordered by actual `period_end`
- Descriptive post-2023 financial changes and cross-company summaries
- Source-data coverage and P5 data-quality findings
- SEC fact provenance, including tag, accession, unit, taxonomy version, and calculation method

The dashboard includes Home, Company Analysis, Financial Performance, Cash Flow, AI-Era Analysis, Data Explorer, Data Quality, Methodology, and About FinSight. It offers page-local company/date filters and persistent light/dark themes. The Budget vs Actual area does not contain budget data: it identifies the gap and can display historical SEC actual-to-actual comparisons only.

## Data coverage

The current verified dataset covers 12 public companies and quarterly SEC Financial Statement Data Sets from 2023 Q1 through 2026 Q2. The normalized analytical layer contains 1,151 financial facts and nine standardized metrics:

| Metric | Type |
| --- | --- |
| Revenue | Flow |
| Operating income | Flow |
| Net income | Flow |
| Operating cash flow | Flow |
| Capital expenditure | Flow |
| Research and development | Flow |
| Total assets | Instant |
| Total liabilities | Instant |
| Cash and cash equivalents | Instant |

Companies included: Microsoft, Apple, Amazon, NVIDIA, Alphabet, Meta, Intel, Oracle, Cisco, Netflix, Tesla, and Qualcomm.

## Observed results

Results below summarize the current P6 trajectory artifact using each company’s first and last available observation in the analysis window. Dates differ by issuer and metric; these are descriptive comparisons, not rankings or causal estimates.

- Revenue increased between endpoints for 11 of 12 companies; Tesla decreased.
- NVIDIA’s observed revenue rose from about $7.2 billion at its first P6 endpoint (2023-04-30) to about $81.6 billion at its last endpoint (2026-04-30).
- Operating margin increased for 9 of 12 companies; Intel, Qualcomm, and Tesla decreased.
- Net margin increased for 10 of 12 companies; Intel and Tesla decreased.
- The P6 revenue endpoint median is 40.5890%. Its pooled QoQ and YoY revenue comparison medians are 3.9051% and 12.5195%, respectively. Endpoint medians use one beginning-to-end observation per company; QoQ/YoY medians pool available company-period rows equally.
- The verified P5 audit reports 33 PASS, 11 EXPECTED SPARSITY, 0 WARNING, and 0 FAILURE.

Observed change during the post-2023 AI expansion period does not establish that AI caused revenue or margin changes. FinSight has no company-level AI adoption measure, matched control group, causal identification, or controls for macroeconomic conditions, acquisitions, prices, product mix, or accounting changes.

## Architecture

```text
SEC XBRL filing datasets
		-> extraction and controlled concept mapping
		-> standardized quarterly facts
		-> PostgreSQL tables and SQL analytics
		-> Python KPI and descriptive analysis
		-> data-quality validation
		-> Streamlit dashboard
```

The dashboard is a presentation layer over existing P4/P6 CSVs and P5 reports. It does not connect to PostgreSQL, recalculate P2–P6 measures, fill missing values, or synthesize Q4 flow values. Period chronology uses actual `period_end`; reported fiscal-year labels are not treated as a universal time index.

## Technology

Python, Pandas, NumPy, PostgreSQL, SQLAlchemy, PostgreSQL/SQLite drivers, Streamlit, Plotly, pytest, and public SEC XBRL data.

## Data source and setup

FinSight uses the SEC’s public [Financial Statement Data Sets](https://www.sec.gov/data-research/sec-markets-data/financial-statement-data-sets). The SEC page provides quarterly ZIP files and documentation for the `SUB`, `NUM`, `TAG`, and `PRE` tables. These are as-filed, XBRL-derived datasets; review SEC filings for authoritative context.

This repository intentionally excludes `data/` and raw quarterly SEC files because they are large generated/source datasets. There is no automated SEC downloader in this project. Download the required quarters from the SEC page, extract each quarter into the project root, and preserve the SEC filenames. The current local source layout is:

```text
2023q1/ ... 2023q4/
2024q1/ ... 2024q4/
2025q1/ ... 2025q4/
2026q1/ ... 2026q2/
	num.txt
	pre.txt
	readme.htm
	sub.txt
	tag.txt
```

The expected generated local directories are:

```text
data/
├── processed/   # normalized company and financial-fact exports
├── analytics/   # P4 and P6 CSV outputs used by the dashboard
├── quality/     # P5 audit reports
└── profiling/   # data profiling outputs
```

These directories and files are created by the corresponding project commands; do not create synthetic replacement data. The dashboard requires the generated analytics and quality artifacts to exist before it can render.

## Installation

```powershell
git clone https://github.com/Max0786234/FinSight.git
cd FinSight
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

On macOS/Linux, activate with `source .venv/bin/activate`.

## PostgreSQL configuration

PostgreSQL is the relational foundation for normalized facts and P3 SQL views. To rebuild database-backed P3/P4/P5 outputs, install/configure a local PostgreSQL instance and copy `.env.example` to `.env`. Set local values for `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, and `DB_PASSWORD`; keep `.env` private. The template contains placeholders only. `DATA_ROOT` and `RAW_DATA_DIR` can be used to point ingestion at local SEC data.

The dashboard itself reads existing files and does not require a live PostgreSQL connection. Recreating the verified dashboard inputs does require the SEC source folders and the pipeline steps below.

## Running FinSight

With the required local data/artifacts available:

```powershell
# Build normalized CSVs only; does not connect to PostgreSQL
python -m finsight.p2 --build-only

# Apply SQL analytics views (requires PostgreSQL and .env)
python -m finsight.p3_sql

# Generate P4 KPI analytics (requires PostgreSQL and .env)
python -m finsight.p4

# Run the read-only P5 pipeline audit (requires PostgreSQL and .env)
python -m finsight.p5_quality

# Generate P6 descriptive outputs from existing P4 CSVs
python -m finsight.p6

# Start the interactive dashboard
streamlit run app.py
```

`python -m finsight.p2` without `--build-only` also loads the normalized facts into PostgreSQL. The dashboard entry point is `app.py`; `main.py` remains an SEC ingestion inspection utility.

## Testing

```powershell
python -m pytest -q
```

Tests cover SEC parsing, fiscal-period semantics, concept mapping, normalization, database constraints, KPI outputs, P5 validation behavior, P6 descriptive analysis, and dashboard data loading/navigation/theme behavior. Tests that use SQLite do not require PostgreSQL; live pipeline commands do.

## Analytical limitations

- The 12-company set is a selected sample, not a representative or matched population.
- Metric availability varies by company and period. Missing values remain missing; no interpolation, zero-filling, annualization, or fabricated Q4 flows are used.
- Fiscal calendars differ; actual `period_end` is used for chronology while SEC fiscal labels are retained as reported.
- P6 is descriptive. It does not measure AI adoption or estimate an AI effect, counterfactual, or statistical significance.
- No budget or synthetic operational dataset is included, so actual budget-versus-actual analysis is unavailable.
- The SEC datasets are as filed and carry the limitations stated on the SEC source page.

## Repository structure

```text
FinSight/
├── app.py
├── finsight/              # ingestion, normalization, analytics, quality, dashboard data
├── tests/                 # unit and dashboard tests
├── sql/                   # P3 views and validation queries
├── docs/                  # methodology, mappings, validation, and analysis
├── requirements.txt
├── .env.example
├── README.md
├── PROJECT_STATE.md
├── PROJECT_CHANGELOG.md
├── RECOVERY_CHECKLIST.md
├── project_state.json
├── data/                  # local generated data; intentionally not committed
└── 2023q1/ ... 2026q2/    # local SEC source folders; intentionally not committed
```

Potential future extensions include richer forecasting, anomaly detection, scenario analysis, and broader verified data sources. They are not implemented in this release.
