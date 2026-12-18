# FinSight

**Live dashboard:** https://finsight-xwhko9ekrs5jmmfjyndabc.streamlit.app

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
- Free cash flow, FCF margin, R&D and CapEx intensity, liabilities-to-assets and cash-to-liabilities ratios
- The full lineage of any number: its SEC filings, the calculation rule and a live recomputation

The dashboard includes Home, Company Analysis, Financial Performance, Cash Flow, AI-Era Analysis, Data Explorer, Fact Provenance, Data Quality, Methodology, and About FinSight, with page-local company/date filters and light/dark themes. A read-only FastAPI exposes the same data and provenance to programs. There is no budget dataset; the period-variance section compares SEC actuals with earlier SEC actuals only.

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
- The P5 data-quality audit reports 38 PASS, 11 EXPECTED SPARSITY, 0 WARNING, 0 FAILURE: every stored source fact reconciles to the raw SEC NUM file, every P4 export matches the SQL views, and every ratio matches an independent recomputation.

Observed change during the post-2023 AI expansion period does not establish that AI caused revenue or margin changes. FinSight has no company-level AI adoption measure, matched control group, causal identification, or controls for macroeconomic conditions, acquisitions, prices, product mix, or accounting changes.

## Architecture

```text
SEC Financial Statement Data Sets (sub/num/pre/tag)
  -> build    P2 normalization: one fact per company/period/metric, with provenance
  -> load     accounting contract, then a converging PostgreSQL load (with a mass-delete guard)
  -> views    P3 SQL analytics (margins, growth, variance, trends, ratios), Alembic-managed
  -> kpis     P4 deterministic CSV exports
  -> quality  P5 independent audit (raw NUM reconciliation, chronology, recomputation)
  -> ai_era   P6 descriptive analysis
  => Streamlit dashboard (reads artifacts)   => FastAPI (reads PostgreSQL, GET only)
```

`python -m finsight.pipeline` runs every stage and writes `data/runs/<run_id>/manifest.json`
(stage status, timings, row counts, output hashes, input fingerprint, git commit). Chronology uses
actual `period_end`; SEC fiscal-year labels are kept as reported but never used as a time index.
Details: [docs/TECHNICAL_DESIGN.md](docs/TECHNICAL_DESIGN.md), [docs/DATABASE_DESIGN.md](docs/DATABASE_DESIGN.md),
[docs/API_DOCUMENTATION.md](docs/API_DOCUMENTATION.md), [docs/METHODOLOGY.md](docs/METHODOLOGY.md),
[docs/DATA_QUALITY_VALIDATION.md](docs/DATA_QUALITY_VALIDATION.md).

## Technology

Python 3.12+, pandas/pyarrow, PostgreSQL 16, SQLAlchemy Core, Alembic, FastAPI, Streamlit, Plotly,
pytest, ruff, GitHub Actions, Docker Compose, and public SEC XBRL data.

## Data source and setup

FinSight uses the SEC’s public [Financial Statement Data Sets](https://www.sec.gov/data-research/sec-markets-data/financial-statement-data-sets). The SEC page provides quarterly ZIP files and documentation for the `SUB`, `NUM`, `TAG`, and `PRE` tables. These are as-filed, XBRL-derived datasets; review SEC filings for authoritative context.

The raw quarterly SEC files (about 8 GB) are not in the repository. The generated outputs the dashboard reads (`data/processed`, `data/analytics`, `data/quality`, about 1.6 MB) are committed, so the dashboard runs from a fresh clone without SEC files or a database. To rebuild them, there is no automated SEC downloader in this project: Download the required quarters from the SEC page, extract each quarter into one folder (the project root by default, or any folder named by `FINSIGHT_SEC_ROOT`), and preserve the SEC filenames. The expected layout is:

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

Generated outputs:

```text
data/
├── processed/   # normalized company and financial-fact exports (committed)
├── analytics/   # P4 and P6 CSV outputs used by the dashboard (committed)
├── quality/     # P5 audit reports (committed)
└── runs/        # one manifest.json per pipeline run (local only)
```

These files are produced by the pipeline from the SEC source; they are never hand-edited or synthetic.

## Installation

```powershell
git clone https://github.com/Max0786234/FinSight.git
cd FinSight
py -3.12 -m venv .venv                 # macOS/Linux: python3.12 -m venv .venv
.venv\Scripts\Activate.ps1             # macOS/Linux: source .venv/bin/activate
python -m pip install -r requirements-dev.txt -e .
streamlit run app.py                   # dashboard from the committed artifacts, no database needed
copy .env.example .env                 # only for the pipeline/API: fill in the database settings
```

Configuration is environment-driven (see `.env.example`): `FINSIGHT_DATABASE_URL` (or the `DB_*`
parts), `FINSIGHT_SEC_ROOT` (folder holding `2023q1/` …), `FINSIGHT_DATA_DIR`, and the company
universe in `config/companies.toml`. `.env` is git-ignored; never commit credentials.

## Running FinSight

```powershell
python -m alembic upgrade head          # create/upgrade the schema (new database)
python -m finsight.pipeline             # build -> load -> views -> kpis -> quality -> ai_era
python -m finsight.pipeline --stages build          # normalization only, no database needed
python -m finsight.pipeline --from kpis             # rerun from P4
python -m finsight.pipeline --resume <run_id>       # continue a failed run
streamlit run app.py                    # dashboard on http://localhost:8501
python -m finsight.api                  # API on http://127.0.0.1:8000 (docs at /docs)
```

An existing database created before migrations must be stamped, not upgraded from scratch; follow
`migrations/README`. The per-stage commands (`python -m finsight.p2` … `finsight.p6`) still work.

### Streamlit Community Cloud

The dashboard needs only `app.py`, `finsight/`, `requirements.txt` and the committed `data/`
artifacts, so it deploys as is: on [share.streamlit.io](https://share.streamlit.io) choose
**Create app**, select this repository, branch `main`, main file `app.py`, and under
**Advanced settings** choose Python 3.12. No secrets are needed (the dashboard does not connect to
a database). The API and pipeline are not part of the hosted app.

### Docker Compose

```powershell
# .env: POSTGRES_PASSWORD=... and FINSIGHT_SEC_HOST_DIR=<folder with the SEC quarters>
docker compose up -d db
docker compose run --rm migrate
docker compose run --rm pipeline
docker compose up -d api dashboard      # http://127.0.0.1:8000/docs, http://127.0.0.1:8501
```

## Testing

```powershell
python -m pytest -q                                         # hermetic: no data, no database
$env:FINSIGHT_TEST_DATABASE_URL = "postgresql+psycopg2://finsight:finsight@localhost:55432/finsight_test"
docker run -d --rm --name finsight-test-pg -e POSTGRES_USER=finsight -e POSTGRES_PASSWORD=finsight `
  -e POSTGRES_DB=finsight_test -p 127.0.0.1:55432:5432 postgres:16
python -m pytest -q                                         # + PostgreSQL views, migrations, API, pipeline
$env:FINSIGHT_SEC_ROOT = "<SEC folder>"
python -m pytest -q                                         # + real SEC data
ruff check . ; ruff format --check .
```

Tests that need something missing are skipped with the reason. The PostgreSQL test database name
must contain `test` (its schema is dropped). A synthetic SEC fixture (`tests/sec_fixtures.py`)
covers YTD derivation, amendments, segment/comparative exclusion, competing concepts and an
NVIDIA-shaped January fiscal year. CI (GitHub Actions) runs lint, the suite on Python 3.12 and 3.13
with a PostgreSQL service, `pip-audit`, and a Docker build.

## Analytical limitations

- The 12-company set is a selected sample, not a representative or matched population.
- Metric availability varies by company and period. Missing values remain missing; no interpolation, zero-filling, annualization, or fabricated Q4 flows are used.
- Fiscal calendars differ; actual `period_end` is used for chronology while SEC fiscal labels are retained as reported.
- P6 is descriptive. It does not measure AI adoption or estimate an AI effect, counterfactual, or statistical significance.
- No budget or synthetic operational dataset is included, so actual budget-versus-actual analysis is unavailable.
- Partial amendments would replace a whole fiscal period (the current data contains none).
- The API has no authentication; it is read-only and bound to localhost in Compose.
- The SEC datasets are as filed and carry the limitations stated on the SEC source page.

## Repository structure

```text
FinSight/
├── app.py                 # Streamlit dashboard
├── finsight/              # pipeline, normalization, contract, database, analytics, quality, API
├── migrations/            # Alembic revisions + frozen view SQL
├── sql/                   # current view definitions and validation queries
├── config/companies.toml  # company universe
├── tests/                 # hermetic, PostgreSQL, real-data and dashboard tests
├── docs/                  # technical design, database, API, methodology and validation notes
├── Dockerfile, docker-compose.yml, .github/workflows/ci.yml
├── pyproject.toml, requirements.txt, requirements-dev.txt, .env.example
├── data/                  # generated artifacts read by the dashboard
└── 2023q1/ ... 2026q2/    # SEC source folders; not committed
```

Not implemented: Q4 flow derivation (FY − Q3 YTD), per-fact amendment handling, and a separate
read-only database role. Forecasting and anomaly detection are out of scope.
