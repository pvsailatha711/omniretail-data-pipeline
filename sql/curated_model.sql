-- schema.sql
-- DDL for all five curated tables in omniretail.db.
-- These are created automatically by src/ingest.py (pandas to_sql);
-- this file documents the intended schema for review and manual recreation.

-- ---------------------------------------------------------------------------
-- Dimensions
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS dim_customer (
    customer_key            TEXT PRIMARY KEY,
    full_name               TEXT,
    email                   TEXT,           -- NULL when missing (DQ002)
    phone                   TEXT,
    standard_country        TEXT,           -- normalised to 'USA'
    standard_state          TEXT,           -- 2-letter code
    signup_date             TEXT,           -- YYYY-MM-DD
    loyalty_tier            TEXT,
    duplicate_resolution_flag  INTEGER      -- 1 = flagged, 0 = clean (DQ013)
);

CREATE TABLE IF NOT EXISTS dim_product (
    product_key   TEXT PRIMARY KEY,
    product_name  TEXT,
    category      TEXT,
    unit_price    REAL,
    active_flag   TEXT                      -- 'Y' or 'N'; inactive rows kept for FK integrity
);

-- ---------------------------------------------------------------------------
-- Facts
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS fact_order (
    order_key                TEXT PRIMARY KEY,
    customer_key             TEXT,
    product_key              TEXT,
    order_date               TEXT,   -- YYYY-MM-DD (normalised from mixed formats)
    quantity                 INTEGER,
    order_status             TEXT,
    shipping_state           TEXT,   -- 2-letter code
    gross_order_amount              REAL,   -- raw order total from source (= gross_order_amount)
    calculated_order_amount  REAL,   -- quantity × unit_price from dim_product; NULL when product is invalid
    order_amount_variance    REAL,   -- gross_order_amount − calculated_order_amount; NULL when unmatchable

    -- DQ flags (1 = issue present)
    invalid_customer_ref   INTEGER DEFAULT 0,   -- customer_key not in dim_customer       (DQ005)
    invalid_product_ref    INTEGER DEFAULT 0,   -- product_key not in dim_product          (DQ006)
    inactive_product_used  INTEGER DEFAULT 0,   -- product exists but active_flag = N      (DQ006)
    suspicious_quantity    INTEGER DEFAULT 0,   -- completed order with qty <= 0           (DQ007)
    dq008_mismatch         INTEGER DEFAULT 0,   -- gross_order_amount differs from qty × price    (DQ008)

    FOREIGN KEY (customer_key) REFERENCES dim_customer (customer_key),
    FOREIGN KEY (product_key)  REFERENCES dim_product  (product_key)
);

CREATE TABLE IF NOT EXISTS fact_payment (
    payment_key     TEXT PRIMARY KEY,
    order_key       TEXT,
    payment_date    TEXT,                   -- YYYY-MM-DD
    payment_method  TEXT,
    payment_status  TEXT,
    payment_amount  REAL,

    -- DQ flags (1 = issue present)
    orphan_payment  INTEGER DEFAULT 0,      -- order_key not in fact_order (DQ009)
    amount_mismatch INTEGER DEFAULT 0,      -- settled amount != gross_order_amount (DQ010)

    FOREIGN KEY (order_key) REFERENCES fact_order (order_key)
);

CREATE TABLE IF NOT EXISTS fact_customer_issue (
    ticket_id             TEXT PRIMARY KEY,
    customer_key          TEXT,
    created_date          TEXT,             -- YYYY-MM-DD; NULL when unparseable (DQ011)
    channel               TEXT,
    issue_category        TEXT,
    sentiment             TEXT,
    description           TEXT,

    -- DQ flags (1 = issue present)
    invalid_timestamp     INTEGER DEFAULT 0,    -- created_ts could not be parsed  (DQ011)
    invalid_customer_ref  INTEGER DEFAULT 0,    -- customer_key not in dim_customer (DQ012)

    FOREIGN KEY (customer_key) REFERENCES dim_customer (customer_key)
);

-- ---------------------------------------------------------------------------
-- Audit
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS dq_log (
    "table"      TEXT,   -- curated table the issue was found in
    record_id    TEXT,   -- primary key of the affected record
    rule_id      TEXT,   -- DQ001–DQ012 from spec; DQ013 = suspected cross-ID duplicate
    description  TEXT
);
