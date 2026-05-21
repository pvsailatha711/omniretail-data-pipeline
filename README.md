# OmniRetail - Local Data Pipeline

A fully local, reproducible data management solution for OmniRetail's
**Customer-360 and Order Reconciliation** initiative.

---

## What This Project Does

| Stage                 | Script                  | Description                                                                                                                          |
|-----------------------|-------------------------|--------------------------------------------------------------------------------------------------------------------------------------|
| Ingestion & Cleaning  | `src/ingest.py`         | Reads raw CSV/JSONL source files, cleans and normalises them, and loads curated tables into a local SQLite database                  |
| Data Quality          | `src/quality_checks.py` | Runs null-check, duplicate, referential-integrity, and amount-reconciliation assertions; produces the DQ report and `exceptions.csv` |
| Analytics & Reporting | `src/reporting.py`      | Executes plain-SQL business queries and writes a Markdown report to `outputs/business_answers.md`                                    |

No cloud services, no paid APIs — everything runs on your machine.

---

## Tech Stack

| Tool   | Version  | Purpose                                     |
|--------|----------|---------------------------------------------|
| Python | 3.10+    | Runtime                                     |
| pandas | 2.x      | File ingestion and dataframe-level cleaning |
| SQLite | (stdlib) | Curated data store and SQL analytics engine |
| pytest | 8.x      | Automated test suite                        |

---

## Project Structure

```
OmniRetail/
├── input_data/                    ← source files (CSV, JSONL)
├── src/
│   ├── pipeline.py                ← single-command pipeline runner
│   ├── ingest.py                  ← ingestion, cleaning, DQ flagging, dq_log
│   ├── transform.py               ← parse_date, standardize_state helpers
│   ├── quality_checks.py          ← DQ report + exceptions.csv export
│   └── reporting.py               ← business analytics queries
├── sql/
│   ├── curated_model.sql          ← DDL for all curated tables
│   └── business_questions.sql     ← standalone SQL for all 5 business questions
├── tests/
│   └── test_quality_checks.py     ← pytest test suite (33 checks)
├── outputs/
│   ├── curated.sqlite             ← SQLite database (created by pipeline)
│   ├── data_quality_report.md     ← DQ report (generated)
│   ├── business_answers.md        ← analytics answers (generated)
│   └── exceptions.csv             ← spec-compliant exception log (generated)
├── APPROACH.md                    ← design decisions and tradeoffs
├── AI_USAGE.md                    ← agentic tool usage log
├── requirements.txt
└── README.md
```

---

## Setup

```bash
# 1. Create and activate a virtual environment
python -m venv .venv

# Windows
.venv\Scripts\activate

# macOS / Linux
source .venv/bin/activate

# 2. Install dependencies
pip install -r requirements.txt
```

---

## How to Run

### Single command (recommended)

```bash
python src/pipeline.py
```

This runs all three stages in order and prints a summary when done.

### Stage by stage

```bash
python src/ingest.py          # Stage 1 — ingest raw files, build curated tables, write dq_log
python src/quality_checks.py  # Stage 2 — DQ report → outputs/data_quality_report.md + outputs/exceptions.csv
python src/reporting.py       # Stage 3 — business analytics → outputs/business_answers.md
```

### Tests

```bash
pytest tests/test_quality_checks.py -v
```

---

## Outputs

| File                             | Description                                               |
|----------------------------------|-----------------------------------------------------------|
| `outputs/curated.sqlite`         | Queryable SQLite database with all curated tables         |
| `outputs/data_quality_report.md` | Full DQ report — flagged rows, rule summaries, duplicates |
| `outputs/exceptions.csv`         | Spec-compliant exception log (rule_id, severity, action)  |
| `outputs/business_answers.md`    | SQL-driven answers to all 5 business questions            |

---

## Data Sources

All raw source files are in `input_data/`. Supported formats: CSV and JSONL.
Do not modify files in `input_data/` — the pipeline reads them as-is.

---

## Assumptions

### Date formats

Source files contain dates in at least six formats (`YYYY-MM-DD`, `MM/DD/YYYY`, `YYYY/MM/DD`,
`MM-DD-YYYY`, ISO 8601 with and without timezone). All are normalised to `YYYY-MM-DD` by
`parse_date()`. Ambiguous values (e.g. `01/02/2025`) are treated as `MM/DD/YYYY` (US locale).
Values that cannot be parsed are stored as `NULL` and logged as `DQ011`.

### Referential integrity violations

Orders or payments that reference a non-existent customer or product are **kept** in the curated
table with a boolean flag set (`invalid_customer_ref`, `invalid_product_ref`). They are never
silently dropped, so downstream queries can include or exclude them explicitly.

### Duplicate customer resolution

- **Same `customer_id`**: first occurrence is kept; subsequent rows are discarded and logged as `DQ001`.
- **Different `customer_id`, same name + phone**: both records are retained and flagged
  `is_suspected_duplicate = 1` (`DQ013`). Automatic merging is not performed — a human should
  confirm before combining order histories.

### Inactive products

Products with `active_flag = N` are kept in `dim_product` so that `fact_order` can reference them.
Orders using inactive products are flagged `inactive_product_used = 1` rather than rejected.

### Payment matching

A payment is considered mismatched only when `order_status = completed` **and**
`payment_status = settled`. Refunds, voids, and in-flight payments are excluded from the mismatch
check by design.
