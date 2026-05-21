# Approach — Design Decisions, Assumptions, and Tradeoffs

---

## Architecture Overview

The pipeline follows a classic medallion pattern compressed into two layers:

- **Raw layer** (`input_data/`): source files untouched, read once by `ingest.py`
- **Curated layer** (`outputs/curated.sqlite`): cleaned, normalised SQLite tables

Three scripts handle distinct concerns:

| Script                  | Responsibility                                    |
|-------------------------|---------------------------------------------------|
| `src/ingest.py`         | Read, clean, flag, and load all tables            |
| `src/quality_checks.py` | Query curated tables; produce DQ report           |
| `src/reporting.py`      | Run business-question SQL; write analytics report |

---

## Why SQLite Over DuckDB

SQLite was chosen deliberately over DuckDB or a hosted warehouse for these reasons:

1. **Zero-dependency** — SQLite ships with Python's stdlib; no pip install, no binary, no server.
2. **Reproducibility** — the `.sqlite` file is a single portable artefact anyone can open with DB Browser or the `sqlite3` CLI.
3. **Sufficient for this dataset** — at ~100 rows across five tables, there is no performance case for a columnar engine.
4. **Plain SQL compatibility** — every query in `business_questions.sql` is standard SQL-92 and runs unchanged on PostgreSQL or DuckDB if the dataset grows.

The tradeoff is that SQLite has limited analytical functions (no `PERCENTILE_CONT`, limited window functions in older builds). This did not affect any of the five business questions here.

---

## Dimension / Fact Modelling

A minimal star schema was chosen over a flat denormalised table because:

- **Referential integrity flags become meaningful** — `invalid_customer_ref` on `fact_order` only has value if `dim_customer` is the authoritative source.
- **Dimensions stay stable** — product names and customer profiles are written once; orders and payments reference them by key.
- **Easier extension** — adding `dim_date` or `dim_channel` later does not require rewriting the fact tables.

`dim_customer` and `dim_product` are written first so that fact-table build functions can validate foreign keys against them within the same run.

---

## Duplicate Resolution Strategy

**Exact duplicate IDs (`DQ001`, `DQ004`)**

When the same primary key appears more than once (e.g. `C006`, `O1018`), the first occurrence is kept and all subsequent rows are discarded. First-occurrence semantics are the safest default when there is no timestamp to determine which row is "latest".

**Cross-ID suspected duplicates (`DQ013`)**

When different IDs share the same `(first_name, last_name, phone)` triple, both records are retained and flagged `duplicate_resolution_flag = 1`. Automatic merging was ruled out because:

- The loyalty tier or email might legitimately differ (household vs. individual accounts).
- An incorrect merge would corrupt order history irrecoverably.
- The flag gives the business team the information they need to decide.

---

## Flags Over Drops

Bad rows are **flagged and kept**, not silently dropped, for three reasons:

- **Auditability** — a reviewer can see exactly which rows have problems and why.
- **Downstream choice** — an analyst may still want to count `invalid_customer_ref` orders in a leakage report.
- **Reversibility** — dropping data is permanent; a flag can be ignored or filtered at query time.

The only rows dropped are exact-duplicate primary keys (`DQ001`, `DQ004`), because retaining them would produce double-counting with no safe way to disambiguate without additional source context.

---

## Date Parsing Strategy

Thirteen distinct format strings are tried in order (cheapest first) before falling back to pandas' flexible UTC-aware parser. The format list was built by inspecting every date field in every raw file — not assumed from the spec.

`None` is returned (never a fabricated date) when a value cannot be parsed, so downstream aggregations remain honest.

---

## Payment Reconciliation Logic

`amount_mismatch` is only set when **both** conditions hold:

- `order_status = 'completed'` on the order side
- `payment_status = 'settled'` on the payment side

This avoids false positives on voided, refunded, or in-flight payments where a mismatch is expected by design. Amounts are compared after `ROUND(..., 2)` to guard against floating-point noise.

---

## Known Limitations

1. **SQLite FK enforcement** — `PRAGMA foreign_keys = ON` must be set per connection; tools that bypass it can insert orphan rows.
   _Mitigation: use a proper RDBMS or enforce the pragma in every connection._

2. **Ambiguous date parsing** — `parse_date` always resolves ambiguous dates (e.g. `01/02/2025`) as MM/DD/YYYY (US locale).
   _Mitigation: add a locale parameter or enforce ISO 8601 at the source system._

3. **Exact phone matching for duplicates** — reformatted numbers (`+1-312-555-0101` vs `312-555-0101`) are not detected as the same.
   _Mitigation: normalise phone to E.164 before comparison._

4. **Module-level DQ list** — `dq_issues` is not thread-safe; parallel ingestion calls would cause race conditions.
   _Mitigation: replace with a thread-safe queue or a database-backed log._

5. **Full re-run on every execution** — `if_exists='replace'` means no incremental ingestion support.
   _Mitigation: add watermark columns and upsert logic for production use._

---

## What I Would Improve With More Time

1. **Incremental ingestion** — track a high-water mark (e.g. `max(order_date)`) and only process new rows on subsequent runs.
2. **Configurable DQ rules** — externalise rules like "quantity must be > 0" into `data_quality_rules.csv` rather than hard-coding them in Python.
3. **dbt-style lineage** — express each curated table as a SQL `SELECT` with a documented dependency graph, making transformation logic inspectable without reading Python.
4. **Automated tests in CI** — wire `tests/test_quality_checks.py` into a GitHub Actions workflow so every change is verified against a fixture database.
5. **Output formats** — export curated tables to Parquet alongside SQLite for compatibility with pandas, DuckDB, or Spark in a larger data platform.
