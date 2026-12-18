# FinSight technical design

Audience: engineers reviewing or extending FinSight. This document describes how the system works,
why each design decision was made, what was rejected, and the measured evidence behind it.

## 1. System overview

```mermaid
flowchart LR
    SEC[(SEC Financial Statement<br/>Data Sets<br/>sub/num/pre/tag)] --> B[build<br/>P2 normalize]
    B -->|processed/*.csv| L[load<br/>contract + converging upsert]
    L --> PG[(PostgreSQL<br/>tables + views<br/>Alembic-managed)]
    PG --> V[views<br/>P3 SQL]
    V --> K[kpis<br/>P4 export]
    K -->|analytics/*.csv| Q[quality<br/>P5 audit]
    SEC -. raw NUM reconciliation .-> Q
    K --> A[ai_era<br/>P6 descriptive]
    Q -->|quality/*| D[Streamlit dashboard]
    K --> D
    A --> D
    PG --> API[FastAPI<br/>read-only]
    M[(runs/&lt;id&gt;/manifest.json)]
    B & L & V & K & Q & A -.-> M
```

One command runs every stage in order: `python -m finsight.pipeline`. Each stage is also runnable
alone (`--stages`, `--from`) and the legacy per-stage modules (`finsight.p2` … `finsight.p6`) still work.

| Layer | Module | Responsibility |
| --- | --- | --- |
| Configuration | `finsight/settings.py`, `config/companies.toml` | Typed, validated settings from env/.env; company universe as data |
| Normalization (P2) | `finsight/standardization/dataset.py`, `concepts.py` | SEC rows → one fact per company/period/metric with provenance |
| Contract | `finsight/standardization/contract.py` | Accounting invariants checked before any write |
| Persistence | `finsight/database.py`, `migrations/` | Schema, converging load, value validation, migrations |
| SQL analytics (P3) | `sql/analytics_views.sql`, `finsight/p3_sql.py` | Margins, growth, variance, trends, ratios as views |
| KPI export (P4) | `finsight/analytics/kpi_analysis.py` | Deterministic CSV exports of the views |
| Quality (P5) | `finsight/quality/data_quality.py` | Independent audit: raw NUM, chronology, coverage, recomputation |
| Descriptive (P6) | `finsight/analytics/ai_era.py` | Endpoint and pooled change summaries, non-causal |
| Orchestration | `finsight/pipeline.py`, `finsight/io.py`, `finsight/logging_config.py` | Stage runner, manifest, resume, atomic writes, logs |
| Read API | `finsight/repository.py` → `services.py` → `api.py` | SQL → rules/provenance → HTTP |
| Dashboard (P7) | `app.py`, `finsight/dashboard_data.py` | Read-only presentation of artifacts |

## 2. Accounting semantics

These rules define what a number means; every design decision below preserves them.

* **Flow vs instant.** Flows (revenue, income, cash flows, CapEx, R&D) cover a duration; instants
  (assets, liabilities, cash) are balances at `period_end`. SEC `qtrs` gives the duration: 0 instant,
  1 one quarter, 2–3 year-to-date, 4 annual.
* **Quarterly flows.** A quarter is either reported directly (`qtrs = 1`, `reported_standalone`) or
  derived as current YTD minus prior YTD from consecutive filings (`ytd_difference`, e.g. 6-month
  minus 3-month). Annual (`qtrs = 4`) facts are never used, so **Q4 flows are never produced**;
  deriving them (FY − Q3 YTD) would need its own validated method and is not implemented.
* **Consolidated entity only.** Facts with `segments` or `coreg` are excluded.
* **Revisions.** For each company/fiscal period the latest filing (by `filed`, then accession) wins.
* **Chronology.** `period_end` is the only time key. SEC `fy` labels are reported metadata: NVIDIA's
  10-K for 2024-01-31 says `fy = 2023` while the preceding 10-Qs say `fy = 2024`.
* **Missing stays missing.** No interpolation, zero-filling or annualization anywhere.

## 3. Design decisions

Each decision lists the problem, the choice, the alternatives and the trade-off.

### 3.1 Date-based comparison baselines

**Problem.** Ordering history by `fiscal_year * 4 + quarter` is not chronological for NVIDIA, so
instant metrics would take "previous" values from *later* periods. On the real data that ordering
gives 15 wrong NVIDIA QoQ baselines: 6 look-ahead values (e.g. 2023-04-30 total assets compared
with the 2024-01-31 balance), 3 stale values (the 2025-01-31 "previous quarter" would be the
2023-10-31 balance) and 6 nulls where a valid adjacent quarter exists, plus wrong trailing
averages and counts (33 and 12 rows).

**Choice.** Order by `period_end` within (cik, metric, unit). A QoQ baseline is accepted only if it
is 70–110 days earlier (a missing quarter is never skipped over). The YoY baseline is the same
fiscal-quarter label 330–400 days earlier (LATERAL join, nearest first). The same tolerances are used
by P6 in Python, so SQL and Python share one definition.

**Alternatives.** (a) Re-label NVIDIA's fiscal years: rejected, it rewrites SEC metadata. (b) Use
`LAG(…, 4)` for YoY: rejected, Q4 flows never exist, so "4 rows back" is usually the wrong quarter
(with that rule the time-series YoY column is null in 846 of 1,151 rows).

**Evidence.** Label-ordered vs date-ordered SQL on the real data: `financial_variance_inputs`
(699 rows) is identical under both rules; `financial_time_series_inputs` differs only in the NVIDIA
rows above and gains 504 YoY baselines, with 0 other values different. The time-series baselines
equal the variance view's on 699/699 flow rows, and all 320 instant YoY baselines are 330–400 days
earlier.

**Trade-off.** A filer whose quarters are irregular (e.g. a 52/53-week calendar shifting by more
than the tolerance) loses a baseline rather than getting a wrong one. Correctness over coverage.

**Deployment detail.** `CASE` drops the `numeric(30,6)` modifier, and `CREATE OR REPLACE VIEW`
refuses to change a column type on an existing database. Explicit casts keep every view column type
stable across migrations (168 columns checked).

### 3.2 Converging load with a mass-delete guard

**Problem.** An insert/update-only loader keeps facts dropped from the dataset forever, and a fact whose method changed from `ytd_difference` to `reported_standalone` kept an orphan
`prior_ytd` source row.

**Choice.** In the same transaction as the upsert, delete source rows not produced by the new
dataset, facts absent from it, then periods and companies left without children. Abort and roll
back if more than `max_delete_fraction` (default 10%) of existing facts would be deleted.

**Alternatives.** Truncate-and-reload (simple, but a failed load leaves an empty database and the
fact ids change on every run, breaking API links); soft-delete flags (keeps history, but every
query must filter and nothing needs history today).

**Trade-off.** A legitimately large change (new concept mapping) needs an explicit
`--max-delete-fraction`. That friction is the point.

### 3.3 Accounting contract before load

Database constraints guarantee structure, not meaning. `contract.py` enforces: USD only;
`data_type` equals the metric catalog; method consistent with SEC duration (instant `qtrs=0`,
standalone `qtrs=1`, derived `qtrs` 2–3 with a prior YTD exactly one quarter shorter);
value equals source value, or current minus prior YTD, exactly in `Decimal`; known metric and
company; unique fact key; non-empty dataset (which also protects the pruning load). The real
dataset passes all rules in 43 ms; each rule has a test that breaks it.

### 3.4 Orchestrator, manifest and resume

`finsight/pipeline.py` runs `build → load → views → kpis → quality → ai_era`. Each run writes
`data/runs/<run_id>/manifest.json`: git commit and dirty flag, library versions, redacted DB URL,
a size/mtime fingerprint of every SEC input file, and per stage status, duration, metrics and the
SHA-256 of each output. `--resume <run_id>` skips a stage only if it succeeded before, the input
fingerprint is unchanged and its outputs still hash the same.

*Why not Airflow/Prefect/Dagster?* Six sequential stages on one machine, run quarterly. A
scheduler adds a service, a metadata database and a deployment story for no capability the
manifest lacks. The stage functions are plain callables, so wrapping them in a DAG later is easy.

### 3.5 Atomic, deterministic artifacts

* Every CSV/JSON is written to a temp file and moved with `os.replace` (atomic on one volume), so a
  crash never leaves a truncated file for the next stage or the dashboard.
* Line endings are always `\n`. pandas defaults to `os.linesep`, so the same data hashed differently
  on Windows and Linux; a Windows build and a Linux-container build are byte-identical.
* P4 reads every view with `ORDER BY` its unique key (uniqueness verified on the real data). Without
  it, row order would follow the query plan; two runs are byte-identical.

### 3.6 Migrations

Alembic, URL from settings (no credentials in `alembic.ini`). `0001` is the baseline schema with
view SQL frozen per revision in `migrations/sql/`; `0002` applies the date-based views in place;
`0003` adds `financial_ratios`. An existing database is *stamped* at 0001, then upgraded (runbook in
`migrations/README`). Rehearsed on a pre-migration copy holding the real 1,151 facts: data untouched,
`alembic check` reports no drift, P4 outputs byte-identical to a fresh build. A test fails if the
head snapshot and `sql/*.sql` drift apart.

### 3.7 Read-only API on a service layer

`repository.py` holds parameterised SQL only; `services.py` validates input and builds provenance
(source filings, derivation rule, an independent recomputation of current − prior YTD, EDGAR
filing-index links); `api.py` is routing and status codes. GET only. Money is serialised as JSON
strings so `NUMERIC(30,6)` values never pass through binary floating point. The dashboard's
provenance page reuses the same service functions, so both explain numbers identically.

*Why FastAPI rather than more Streamlit?* The dashboard is for people; the API is for programs
(notebooks, other services) and makes provenance addressable by URL. *Why not a write API?* Data
changes only through the audited pipeline.

### 3.8 Financial ratios

`financial_ratios` (one row per company fiscal period): free cash flow = OCF − CapEx (CapEx is
positive cash paid), FCF margin, R&D and CapEx intensity, liabilities/assets, cash/liabilities.
Null when an input is missing, units differ or the denominator is zero. Q4 flow ratios are null;
Q4 balance-sheet ratios exist. On the real data OCF and CapEx always share a calculation basis
(64 standalone pairs, 41 derived pairs), so FCF never mixes bases. P5 recomputes every ratio in
Python with `Decimal` from its own fact query: 168 rows, 0 mismatches.

Not feasible from the nine metrics, so not built: working capital (needs current assets and
liabilities), ROE (needs equity), interest coverage, EBITDA.

## 4. Performance (measured, same machine)

Profiling before optimizing: cProfile showed ~87% of the P2 build in pandas' C CSV parser.

| Measurement | Before | After |
| --- | ---: | ---: |
| `num.txt` 2025q1 (530 MB, 3.66 M rows) parse | 6.20 s | 1.28 s |
| `pre.txt` 2025q1 (751 k rows) parse | 0.98 s | 0.12 s |
| P2 build stage, 14 quarters | 106.2 s | 27.6 s / 31.4 s (two runs) |

Change: the pyarrow CSV engine (already a pinned dependency) for `num`, `pre` and `tag`.
Equivalence: values and missing-value positions identical to the C parser on ~14 M rows, and the
full build output is byte-identical.

Rejected after profiling: a per-quarter Parquet cache. It would save at most the remaining ~13 s of
parsing and needs invalidation keyed on file stats, the universe and the concept rules.

Not optimized on purpose: the P5 audit (83–91 s) re-parses NUM with the C parser so that its raw
reconciliation stays independent of the parser P2 uses. Load, views and P4 each take under 1 s.

## 5. Reliability and observability

* Structured logs: `FINSIGHT_LOG_FORMAT=json` emits one JSON object per line with `stage`,
  `duration_s`, `run_id`, `error` fields; text format for local use.
* Failure handling: a failing stage is recorded in the manifest with its error; the command exits 1;
  `--resume` continues from it.
* Snapshot reads: on PostgreSQL the P5 audit reads in one `REPEATABLE READ` read-only transaction.
* Safety nets: contract (before load), mass-delete guard (during load), bidirectional value
  validation (after load), P5 (after analytics).

## 6. Testing strategy

| Layer | Runs | What it proves |
| --- | --- | --- |
| Hermetic unit/integration | everywhere, no data | period semantics, normalization on a synthetic SEC fixture (incl. an NVIDIA-shaped January filer), contract rules, load convergence, atomic IO, settings, pipeline/manifest/resume, API with a fake repository |
| PostgreSQL (`postgres` marker) | CI service container, local Docker | the PostgreSQL-only SQL (views, ratios, migrations), real API endpoints, full pipeline + P5 PASS, every dashboard page rendered from a fresh synthetic run |
| Real SEC data (`sec_data`) | locally with `FINSIGHT_SEC_ROOT` | normalization against the 8.4 GB source |
| Real artifacts (`artifacts`) | locally with `FINSIGHT_ARTIFACTS_ROOT` | dashboard on the validated outputs |

The synthetic fixture (`tests/sec_fixtures.py`) writes real-format `sub/num/pre/tag` files with
deliberate traps: segment and comparative facts, YTD derivations, an amended 10-Q/A, annual facts to
exclude, competing concepts, a conflicting fact, and a January fiscal year with non-monotonic `fy`.
Tests were checked to fail on the defect they target (the look-ahead tests fail on label-ordered SQL).

## 7. Known limitations

* Q4 flows are not derived; annual flow totals are never complete (by design).
* Twelve hand-picked companies; not representative. The universe is configurable but other filers
  may expose concept-mapping gaps that the contract will reject rather than guess.
* The revision policy replaces a whole period with the latest filing; a partial amendment
  could drop facts. No 10-K/A or 10-Q/A exists in the current data.
* `source_adsh` for derived facts is a composite `"current|prior"` string; the normalized
  `financial_fact_sources` table is the queryable form.
* EDGAR links follow the SEC archive path convention; they were not fetched during testing.
* No authentication on the API: it is read-only and bound to localhost in Compose.
