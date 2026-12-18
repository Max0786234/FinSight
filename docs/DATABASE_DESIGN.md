# FinSight database design

Audience: engineers working on the schema, the loader or the SQL views. PostgreSQL 16 is the
reference database; SQLite is used only by hermetic tests of the loader.

## 1. Entity model

```mermaid
erDiagram
    companies ||--o{ financial_periods : "files"
    financial_periods ||--o{ financial_facts : "has"
    financial_metrics ||--o{ financial_facts : "defines"
    financial_facts ||--|{ financial_fact_sources : "is evidenced by"

    companies {
        varchar10 cik PK
        varchar255 company
    }
    financial_periods {
        int id PK
        varchar10 cik FK
        int fiscal_year "SEC fy label, not a time key"
        varchar2 fiscal_quarter "Q1..Q4"
        date period_end "the time key"
    }
    financial_metrics {
        varchar40 metric_code PK
        varchar16 data_type "FLOW or INSTANT"
        varchar255 description
    }
    financial_facts {
        int id PK
        int financial_period_id FK
        varchar40 metric_code FK
        numeric30_6 value
        varchar32 unit
        varchar32 calculation_method
        text source_adsh "current[|prior] accession"
        numeric30_6 source_value
        numeric30_6 prior_source_value "only for ytd_difference"
    }
    financial_fact_sources {
        int id PK
        int financial_fact_id FK
        varchar16 source_role "standalone, instant, current_ytd, prior_ytd"
        varchar32 source_adsh
        varchar255 source_tag
        date ddate
        int qtrs
        numeric30_6 value
    }
```

Grain: one `financial_facts` row per (company fiscal period, metric). Real data: 12 companies,
168 periods, 1,151 facts (615 reported standalone, 84 YTD-derived, 452 instants), 9 metrics.

## 2. Why this shape

* **Long (EAV-like) facts table, not one wide table per statement.** Nine metrics today, more later;
  adding a metric is a catalog row, not a migration. Wide, analysis-friendly shapes are produced by
  views (`company_period_kpi_comparison`, `financial_ratios`).
* **Periods as a table.** Fiscal labels and `period_end` live once per company period; the unique
  key `(cik, fiscal_year, fiscal_quarter, period_end)` keeps SEC labels as reported while
  `period_end` orders time.
* **Provenance as rows.** `financial_fact_sources` holds one row per SEC fact used: one for reported
  values, two (`current_ytd`, `prior_ytd`) for derived quarters. This is the normalized,
  queryable form of the composite `source_adsh` string on `financial_facts`.
* **`NUMERIC(30, 6)` for money.** Exact decimal arithmetic; values never pass through floats in
  the database, the loader, the contract or the API.

## 3. Integrity rules

| Rule | Where enforced |
| --- | --- |
| `fiscal_quarter IN ('Q1','Q2','Q3','Q4')` | CHECK `ck_financial_period_quarter` |
| `data_type IN ('FLOW','INSTANT')` | CHECK on metrics and facts |
| method ∈ {reported_standalone, ytd_difference, reported_instant} | CHECK `ck_financial_fact_calculation` |
| prior-YTD columns all present iff method is `ytd_difference` | CHECK `ck_financial_fact_prior_source*` |
| `qtrs` 0–4 | CHECK on facts and sources |
| consolidated entity only (`segments`, `coreg` null) | CHECK `ck_financial_fact_source_consolidated` |
| one fact per period and metric; one source per role | UNIQUE constraints |
| referential integrity | FKs (`RESTRICT`; sources `CASCADE` from facts) |
| USD only, data type = catalog, method ↔ SEC duration, value = source arithmetic | `standardization/contract.py`, before load |
| database equals dataset in both directions | `validate_database_values`, after load |

Indexes: `ix_financial_periods_cik_year`, `ix_financial_facts_metric_period`,
`ix_financial_facts_source_adsh`, `ix_financial_fact_sources_adsh_tag`, plus the unique-constraint
indexes. Measured with `EXPLAIN ANALYZE` on the real data (1,151 facts, PostgreSQL 16 in Docker):
the API's per-company facts query executes in 0.95 ms and `financial_ratios` for one company in
1.3 ms. A full read of `financial_time_series_inputs` takes 142 ms because its YoY lookup is a
LATERAL subquery per row over a CTE; acceptable for a batch export run once per pipeline, and the
first thing to rewrite (as a window or indexed self-join) if the universe grows by orders of
magnitude. No index was added without a query that uses it.

## 4. Load semantics

`load_financial_data(engine, facts, companies, prune=True, max_delete_fraction=0.10)`, one transaction:

1. Upsert companies, metric catalog and periods.
2. Insert new facts, update changed facts, leave identical facts untouched (idempotent: a second
   identical load reports only `facts_unchanged`).
3. Replace each fact's source rows when its provenance changed.
4. **Prune** (default): delete source rows no longer produced, facts absent from the dataset, then
   periods and companies left without children.
5. **Guard**: if more than `max_delete_fraction` of existing facts would be deleted, raise
   `UnsafeDeleteError`; the whole transaction rolls back.

`LoadReport` returns inserted/updated/unchanged/deleted counts, which the pipeline records in the
run manifest.

## 5. Views

Core views (`sql/views.sql`): `quarterly_revenue`, `quarterly_operating_income`,
`quarterly_net_income`, `quarterly_cash_flow`, `assets_liabilities_cash`,
`company_period_financial_metrics`.

Analytics views (`sql/analytics_views.sql`):

| View | Grain | Notes |
| --- | --- | --- |
| `quarterly_capex`, `quarterly_rd` | company period | direct flow views |
| `company_period_kpi_comparison` | company Q1–Q3 period | operating and net margin `100 * income / revenue` when units match; NULL on zero revenue |
| `financial_variance_inputs` | company period metric (flows) | QoQ baseline = previous observation 70–110 days earlier; YoY = same fiscal-quarter label 330–400 days earlier; % change on `ABS(baseline)` |
| `quarterly_growth_metrics` | revenue / income subset of the above | |
| `annual_financial_trends` | company fiscal year metric | partial Q1–Q3 sums; `complete_fiscal_year_flow` only with four quarters (never, today) |
| `financial_time_series_inputs` | company period metric | previous observation, same-quarter prior year, trailing 4-observation count/average, all by `period_end` |
| `financial_ratios` | company period | FCF, FCF margin, R&D and CapEx intensity, liabilities/assets, cash/liabilities |

No view uses `fiscal_year` arithmetic for ordering. Percentages are rounded to 4 decimals; amounts
keep stored precision. Column types are kept stable across revisions so `CREATE OR REPLACE VIEW`
updates an existing database in place.

## 6. Migrations

Alembic (`alembic.ini`, `migrations/`). View SQL is frozen per revision in `migrations/sql/`.

| Revision | Change |
| --- | --- |
| `0001` | Baseline: tables as in `METADATA`, views as of commit 6a173c4 |
| `0002` | Date-based baselines in `financial_variance_inputs` and `financial_time_series_inputs` |
| `0003` | Adds `financial_ratios` |

New database: `python -m alembic upgrade head`. Existing pre-migration database: back up, confirm
with `alembic check`, `alembic stamp 0001`, `alembic upgrade head`; rollback with
`alembic downgrade 0001`. Full runbook and rehearsal evidence: `migrations/README`.

The pipeline's `load` stage still calls `create_schema` (idempotent `create_all`) and `views`
re-applies `sql/analytics_views.sql`; both are no-ops on an up-to-date migrated database, and a test
guarantees the head migration's SQL equals those files.

## 7. Access

The API, dashboard, P4 and P5 only read. Today one role does everything. Recommended
for a shared deployment: a `finsight_reader` role with `SELECT` on tables and views for the API and
dashboard, and the owner role used only by the pipeline and migrations.
