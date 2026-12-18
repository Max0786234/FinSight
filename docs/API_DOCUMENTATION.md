# FinSight API

Audience: developers calling the FinSight read API from scripts, notebooks or other services.

Read-only HTTP API over the FinSight PostgreSQL database. Interactive OpenAPI documentation is
served at `/docs` (Swagger UI) and `/redoc`; the machine-readable schema at `/openapi.json`.

## Running

```bash
# local, with FINSIGHT_DATABASE_URL (or DB_* variables) set
python -m finsight.api                 # http://127.0.0.1:8000
uvicorn finsight.api:app --reload      # development

# Docker Compose
docker compose up -d api               # http://127.0.0.1:8000
```

`/quality` reads the P5 report files from `FINSIGHT_DATA_DIR/quality`; every other endpoint reads
the database.

## Conventions

* **GET only.** Data changes only through the pipeline. Other methods return `405`.
* **Money is a string.** Amounts are exact `NUMERIC(30,6)` decimals serialised as JSON strings
  (`"28560000000.000000"`), so no client ever receives a binary-float approximation. Parse with
  `decimal.Decimal` (Python) or a decimal library.
* **Dates** are ISO 8601 (`YYYY-MM-DD`). `period_end` is the chronological key; `fiscal_year` /
  `fiscal_quarter` are the SEC labels as filed and are not monotonic for every issuer.
* **CIK** path parameters accept 1–10 digits; leading zeros are ignored (`0000320193` = `320193`).
* **Errors** are JSON `{"detail": "..."}`:

| Status | When |
| --- | --- |
| 404 | unknown company or fact; no quality report generated yet |
| 405 | non-GET method |
| 422 | malformed CIK, unknown metric, invalid date, `start` after `end`, `fact_id < 1` |
| 503 | `/health` cannot reach the database |

## Endpoints

### `GET /health`

```json
{"status": "ok", "database": "ok"}
```

### `GET /companies`

Companies in the universe with their period coverage.

```json
[{"cik": "1652044", "company": "ALPHABET INC.", "period_count": 14,
  "first_period_end": "2022-12-31", "last_period_end": "2026-03-31"}, ...]
```

### `GET /metrics`

The metric catalog: `metric_code`, `data_type` (`FLOW` or `INSTANT`), `description`.

### `GET /companies/{cik}/facts`

Standardized quarterly facts for one company.

| Query parameter | Meaning |
| --- | --- |
| `metric` | optional metric code, case-insensitive (`REVENUE`, `TOTAL_ASSETS`, ...) |
| `start`, `end` | optional inclusive `period_end` bounds |

Example (real data): `GET /companies/1045810/facts?metric=TOTAL_ASSETS&start=2023-10-01&end=2024-05-01`

```json
{"cik": "1045810", "company": "NVIDIA CORP", "facts": [
  {"fact_id": 107, "fiscal_year": 2024, "fiscal_quarter": "Q3", "period_end": "2023-10-31",
   "metric_code": "TOTAL_ASSETS", "data_type": "INSTANT", "value": "54148000000.000000",
   "unit": "USD", "calculation_method": "reported_instant", "source_tag": "Assets",
   "taxonomy_version": "us-gaap/2023", "source_adsh": "0001045810-23-000227"},
  {"fact_id": 83, "fiscal_year": 2023, "fiscal_quarter": "Q4", "period_end": "2024-01-31", ...}]}
```

Note the SEC labels: the later period (2024-01-31) carries the smaller `fiscal_year`. Order by
`period_end`. `fact_id` values are database ids and can change if the database is rebuilt.

### `GET /facts/{fact_id}/provenance`

Where a number came from: the fact, the rule that produced it, an independent recomputation for
derived quarters, and every SEC source fact with a link to its filing on EDGAR.

Example (real data, Apple fiscal 2023 Q2 operating cash flow, derived from YTD amounts):

```json
{
  "fact": {"fact_id": 664, "cik": "320193", "company": "APPLE INC", "fiscal_year": 2023,
           "fiscal_quarter": "Q2", "period_end": "2023-03-31", "metric_code": "OPERATING_CASH_FLOW",
           "value": "28560000000.000000", "calculation_method": "ytd_difference",
           "source_tag": "NetCashProvidedByUsedInOperatingActivities", ...},
  "derivation": "value = current year-to-date amount - prior year-to-date amount (e.g. six-month YTD - three-month YTD = second-quarter amount)",
  "arithmetic_check": {"current_ytd": "62565000000.000000", "prior_ytd": "34005000000.000000",
                       "difference": "28560000000.000000", "matches_stored_value": true},
  "sources": [
    {"source_role": "current_ytd", "source_adsh": "0000320193-23-000064", "ddate": "2023-03-31",
     "qtrs": 2, "value": "62565000000.000000",
     "edgar_filing_index_url": "https://www.sec.gov/Archives/edgar/data/320193/000032019323000064/0000320193-23-000064-index.htm", ...},
    {"source_role": "prior_ytd", "source_adsh": "0000320193-23-000006", "ddate": "2022-12-31",
     "qtrs": 1, "value": "34005000000.000000", ...}]
}
```

`arithmetic_check` is `null` for reported (non-derived) facts. EDGAR links follow the SEC archive
path convention (`/Archives/edgar/data/<cik>/<accession without dashes>/<accession>-index.htm`).

### `GET /companies/{cik}/kpis`

Rows of the `company_period_kpi_comparison` view (Q1–Q3 periods): revenue, operating and net
income with source tags and methods, operating and net margin %, assets, liabilities, cash.

### `GET /companies/{cik}/ratios`

Rows of the `financial_ratios` view for every period: inputs (revenue, operating cash flow, CapEx,
R&D, assets, liabilities, cash) and `free_cash_flow`, `free_cash_flow_margin_pct`,
`r_and_d_intensity_pct`, `capex_intensity_pct`, `liabilities_to_assets_pct`,
`cash_to_liabilities_ratio`. Ratios are `null` when an input is missing or a denominator is zero;
Q4 flow ratios are always `null` because Q4 flows are not derived.

### `GET /quality`

The latest P5 audit: `generated_at`, `overall_status` (`PASS`, `WARNING`, `FAILURE`), `counts` by
category, and every finding (`category`, `check`, `expected`, `observed`, `details`).

## Python example

```python
from decimal import Decimal
import httpx  # or requests

api = "http://127.0.0.1:8000"
facts = httpx.get(f"{api}/companies/320193/facts", params={"metric": "REVENUE"}).json()["facts"]
revenue = {f["period_end"]: Decimal(f["value"]) for f in facts}
derived = [f for f in facts if f["calculation_method"] == "ytd_difference"]
if derived:
    print(httpx.get(f"{api}/facts/{derived[0]['fact_id']}/provenance").json()["arithmetic_check"])
```

## Design notes

* Layers: `finsight/repository.py` (parameterised SQL) → `finsight/services.py` (validation,
  provenance) → `finsight/api.py` (routing). The dashboard's provenance page reuses the service
  functions.
* No authentication: read-only, and Compose binds the port to `127.0.0.1`. Put it behind an
  authenticating proxy before exposing it on a network.
* Tests: `tests/test_api.py` (fake repository for HTTP behaviour; real endpoints on PostgreSQL).
