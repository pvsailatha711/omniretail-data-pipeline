# ingest.py — ingestion and cleaning logic
# Reads raw source files from input_data/, cleans and normalises them,
# and writes curated tables into the SQLite database at outputs/curated.sqlite.

import json
import sqlite3
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from transform import parse_date, standardize_state  # noqa: E402

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

ROOT_DIR = Path(__file__).resolve().parents[1]
RAW_DIR  = ROOT_DIR / "input_data"
DB_PATH  = ROOT_DIR / "outputs" / "curated.sqlite"

# ---------------------------------------------------------------------------
# Database connection
# ---------------------------------------------------------------------------

def get_connection() -> sqlite3.Connection:
    """Return a sqlite3 connection to the curated database, creating it if absent."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


# ---------------------------------------------------------------------------
# DQ logging
# ---------------------------------------------------------------------------

# Shared list; every ingestion function appends to this so quality.py
# can consume a single consolidated log after all tables are built.
dq_issues: list[dict] = []


def log_dq(table: str, record_id: str, rule_id: str, description: str) -> None:
    """Append one data-quality issue to the shared dq_issues list."""
    dq_issues.append(
        {
            "table": table,
            "record_id": str(record_id),
            "rule_id": rule_id,
            "description": description,
        }
    )


# ---------------------------------------------------------------------------
# Raw file loader
# ---------------------------------------------------------------------------

# Maps logical dataset names to their raw filenames (prefix stripped for clarity).
_RAW_FILES = {
    "customers":       "Agentic_Data_Management_Take_Home_Candidate_Pack_input_data_customers.csv",
    "orders":          "Agentic_Data_Management_Take_Home_Candidate_Pack_input_data_orders.csv",
    "payments":        "Agentic_Data_Management_Take_Home_Candidate_Pack_input_data_payments.csv",
    "products":        "Agentic_Data_Management_Take_Home_Candidate_Pack_input_data_products.csv",
    "support_tickets": "Agentic_Data_Management_Take_Home_Candidate_Pack_input_data_support_tickets.jsonl",
}


# ---------------------------------------------------------------------------
# dim_customer
# ---------------------------------------------------------------------------

# All raw country strings that mean "USA".
_COUNTRY_ALIASES = {"us", "usa", "united states"}


def build_dim_customer(df_raw: pd.DataFrame, conn: sqlite3.Connection) -> None:
    """
    Clean the raw customers DataFrame and write it to dim_customer in SQLite.

    Cleaning steps (in order):
      1. Strip leading/trailing whitespace from every string column.
      2. Deduplicate by customer_id — keep first occurrence, log extras as DQ001.
      3. Normalise country → USA.
      4. Normalise state via standardize_state().
      5. Normalise signup_date via parse_date().
      6. Lowercase + strip email; log missing emails as DQ002.
      7. Detect cross-id suspected duplicates (same first_name + last_name + phone)
         and flag both/all matching records as is_suspected_duplicate = True, logged as DQ013.

    Output columns written to dim_customer:
      customer_key, full_name, email, phone, standard_country, standard_state,
      signup_date, loyalty_tier, duplicate_resolution_flag
    """
    TABLE = "dim_customer"
    df = df_raw.copy()

    # --- 1. Whitespace trim on all string columns ---
    str_cols = df.select_dtypes(include="object").columns
    df[str_cols] = df[str_cols].apply(lambda col: col.str.strip())

    # --- 2. Deduplicate by customer_id (keep first) ---
    is_dup_id = df.duplicated(subset=["customer_id"], keep="first")
    for _, row in df[is_dup_id].iterrows():
        log_dq(
            TABLE,
            row["customer_id"],
            "DQ001",
            f"Duplicate customer_id — row discarded (email: {row.get('email', '')})",
        )
    df = df[~is_dup_id].reset_index(drop=True)

    # --- 3. Normalise country ---
    df["standard_country"] = df["country"].apply(
        lambda v: "USA" if pd.notna(v) and str(v).strip().lower() in _COUNTRY_ALIASES else v
    )

    # --- 4. Normalise state ---
    df["standard_state"] = df["state"].apply(standardize_state)

    # --- 5. Normalise signup_date ---
    df["signup_date"] = df["signup_date"].apply(parse_date)

    # --- 6. Email: lowercase + strip; log missing ---
    df["email"] = df["email"].apply(
        lambda v: str(v).strip().lower() if pd.notna(v) and str(v).strip() != "" else None
    )
    for _, row in df[df["email"].isna()].iterrows():
        log_dq(TABLE, row["customer_id"], "DQ002", "Missing email address")

    # --- 7. Detect cross-id suspected duplicates (same name + phone) ---
    # A null phone cannot reliably identify a person — exclude from grouping.
    df["duplicate_resolution_flag"] = False
    has_phone = df["phone"].notna() & (df["phone"] != "")
    dup_keys = (
        df[has_phone]
        .groupby(["first_name", "last_name", "phone"])
        .filter(lambda g: len(g) > 1)
        .index
    )
    df.loc[dup_keys, "duplicate_resolution_flag"] = True
    for _, row in df.loc[dup_keys].iterrows():
        log_dq(
            TABLE,
            row["customer_id"],
            "DQ013",
            f"Suspected duplicate — same name ({row['first_name']} {row['last_name']}) "
            f"and phone ({row['phone']}) as another customer_id",
        )

    # --- Build output frame with required columns only ---
    df["customer_key"] = df["customer_id"]
    df["full_name"] = df["first_name"].str.strip() + " " + df["last_name"].str.strip()

    output = df[[
        "customer_key",
        "full_name",
        "email",
        "phone",
        "standard_country",
        "standard_state",
        "signup_date",
        "loyalty_tier",
        "duplicate_resolution_flag",
    ]]

    # --- Write to SQLite ---
    output.to_sql(TABLE, conn, if_exists="replace", index=False)
    conn.commit()

    # --- Summary ---
    table_dq_count = sum(1 for i in dq_issues if i["table"] == TABLE)
    print(f"[{TABLE}] Rows written: {len(output)} | DQ issues logged: {table_dq_count}")


# ---------------------------------------------------------------------------
# dim_product
# ---------------------------------------------------------------------------

def build_dim_product(df_raw: pd.DataFrame, conn: sqlite3.Connection) -> None:
    """
    Clean the raw products DataFrame and write it to dim_product in SQLite.

    Cleaning steps:
      - Cast unit_price to float.
      - Preserve active_flag as-is (Y/N); inactive products are kept so
        fact_order can reference them and downstream queries can flag orders
        that used a discontinued product.

    Output columns: product_key, product_name, category, unit_price, active_flag
    """
    TABLE = "dim_product"
    df = df_raw.copy()

    df["product_key"] = df["product_id"]
    df["unit_price"] = pd.to_numeric(df["unit_price"], errors="coerce")

    output = df[["product_key", "product_name", "category", "unit_price", "active_flag"]]

    output.to_sql(TABLE, conn, if_exists="replace", index=False)
    conn.commit()

    print(f"[{TABLE}] Rows written: {len(output)}")


# ---------------------------------------------------------------------------
# fact_order
# ---------------------------------------------------------------------------

def build_fact_order(
    df_raw: pd.DataFrame,
    df_dim_customer: pd.DataFrame,
    df_dim_product: pd.DataFrame,
    conn: sqlite3.Connection,
) -> None:
    """
    Clean the raw orders DataFrame and write it to fact_order in SQLite.

    Cleaning steps:
      1. Deduplicate by order_id — keep first, log extras as DQ004.
      2. Normalise order_ts → order_date via parse_date().
      3. Normalise shipping_state via standardize_state().
      4. Cast quantity to int and order_total to float.

    DQ flags (boolean columns on every row):
      invalid_customer_ref  — customer_id absent from dim_customer  (DQ005)
      invalid_product_ref   — product_id absent from dim_product     (DQ006)
      inactive_product_used — product exists but active_flag = N     (DQ006)
      suspicious_quantity   — status is 'completed' and qty <= 0     (DQ007)

    Output columns:
      order_key, customer_key, product_key, order_date, quantity,
      order_status, shipping_state, order_total,
      invalid_customer_ref, invalid_product_ref,
      inactive_product_used, suspicious_quantity
    """
    TABLE = "fact_order"
    df = df_raw.copy()

    # --- 1. Deduplicate by order_id ---
    is_dup = df.duplicated(subset=["order_id"], keep="first")
    for _, row in df[is_dup].iterrows():
        log_dq(TABLE, row["order_id"], "DQ004", "Duplicate order_id — row discarded")
    df = df[~is_dup].reset_index(drop=True)

    # --- 2. Normalise timestamps → date ---
    df["order_date"] = df["order_ts"].apply(parse_date)

    # --- 3. Normalise shipping_state ---
    df["shipping_state"] = df["shipping_state"].apply(standardize_state)

    # --- 4. Cast numeric columns ---
    df["quantity"]    = pd.to_numeric(df["quantity"],    errors="coerce").astype("Int64")
    df["order_total"] = pd.to_numeric(df["order_total"], errors="coerce")

    # --- Reference sets derived from the dimension tables ---
    valid_customer_keys  = set(df_dim_customer["customer_key"])
    valid_product_keys   = set(df_dim_product["product_key"])
    inactive_product_keys = set(
        df_dim_product.loc[df_dim_product["active_flag"] == "N", "product_key"]
    )

    # --- 5. Flag: invalid_customer_ref (DQ005) ---
    df["invalid_customer_ref"] = ~df["customer_id"].isin(valid_customer_keys)
    for _, row in df[df["invalid_customer_ref"]].iterrows():
        log_dq(
            TABLE, row["order_id"], "DQ005",
            f"customer_id '{row['customer_id']}' not found in dim_customer",
        )

    # --- 6a. Flag: invalid_product_ref (DQ006) ---
    df["invalid_product_ref"] = ~df["product_id"].isin(valid_product_keys)
    for _, row in df[df["invalid_product_ref"]].iterrows():
        log_dq(
            TABLE, row["order_id"], "DQ006",
            f"product_id '{row['product_id']}' not found in dim_product",
        )

    # --- 6b. Flag: inactive_product_used (DQ006) ---
    df["inactive_product_used"] = df["product_id"].isin(inactive_product_keys)
    for _, row in df[df["inactive_product_used"]].iterrows():
        log_dq(
            TABLE, row["order_id"], "DQ006",
            f"product_id '{row['product_id']}' is inactive (active_flag = N)",
        )

    # --- 7. Flag: suspicious_quantity (DQ007) ---
    df["suspicious_quantity"] = (
        (df["order_status"].str.lower() == "completed")
        & (df["quantity"].fillna(0) <= 0)
    )
    for _, row in df[df["suspicious_quantity"]].iterrows():
        log_dq(
            TABLE, row["order_id"], "DQ007",
            f"Completed order has suspicious quantity: {row['quantity']}",
        )

    # --- 8. Flag: dq008_mismatch — order_total vs quantity × unit_price (DQ008) ---
    price_map = df_dim_product.set_index("product_key")["unit_price"].to_dict()

    def _calc_amount(row):
        price = price_map.get(row["product_id"])
        qty   = row["quantity"]
        if price is None or pd.isna(price) or pd.isna(qty):
            return None
        return round(float(qty) * float(price), 2)

    df["calculated_order_amount"] = df.apply(_calc_amount, axis=1)
    df["order_amount_variance"]   = (
        df["order_total"].round(2) - df["calculated_order_amount"]
    ).round(2)
    df["dq008_mismatch"] = (
        (df["order_amount_variance"].abs() > 0.01) & df["order_amount_variance"].notna()
    ).fillna(False)

    for _, row in df[df["dq008_mismatch"]].iterrows():
        pid       = row["product_id"]
        price     = price_map.get(pid)
        price_str = f"{price:.2f}" if price is not None and not pd.isna(price) else "N/A"
        log_dq(
            TABLE, row["order_id"], "DQ008",
            f"order_total {row['order_total']:.2f} != "
            f"qty({int(row['quantity'])}) × unit_price({price_str}) "
            f"= {row['calculated_order_amount']:.2f}",
        )

    # --- Build output frame ---
    df["order_key"]          = df["order_id"]
    df["customer_key"]       = df["customer_id"]
    df["product_key"]        = df["product_id"]
    df["gross_order_amount"] = df["order_total"]

    output = df[[
        "order_key",
        "customer_key",
        "product_key",
        "order_date",
        "quantity",
        "order_status",
        "shipping_state",
        "gross_order_amount",
        "calculated_order_amount",
        "order_amount_variance",
        "invalid_customer_ref",
        "invalid_product_ref",
        "inactive_product_used",
        "suspicious_quantity",
        "dq008_mismatch",
    ]]

    # --- Write to SQLite ---
    output.to_sql(TABLE, conn, if_exists="replace", index=False)
    conn.commit()

    # --- Summary ---
    flag_cols = [
        "invalid_customer_ref",
        "invalid_product_ref",
        "inactive_product_used",
        "suspicious_quantity",
        "dq008_mismatch",
    ]
    print(f"[{TABLE}] Rows written: {len(output)}")
    for col in flag_cols:
        count = int(output[col].sum())
        if count:
            print(f"  {col}: {count} row(s) flagged")


# ---------------------------------------------------------------------------
# fact_payment
# ---------------------------------------------------------------------------

def build_fact_payment(
    df_raw: pd.DataFrame,
    df_fact_order: pd.DataFrame,
    conn: sqlite3.Connection,
) -> None:
    """
    Clean the raw payments DataFrame and write it to fact_payment in SQLite.

    Cleaning steps:
      1. Normalise payment_ts → payment_date via parse_date().
      2. Cast amount to float.

    DQ flags (boolean columns on every row):
      orphan_payment  — order_id absent from fact_order entirely    (DQ009)
      amount_mismatch — completed order + settled payment whose
                        amount differs from the order's order_total  (DQ010)

    Side effect — completed orders in fact_order with no matching
    payment are also logged as DQ010 (no row written for them since
    they live in fact_order, not here).

    Output columns:
      payment_key, order_key, payment_date, payment_method,
      payment_status, amount, orphan_payment, amount_mismatch
    """
    TABLE = "fact_payment"
    df = df_raw.copy()

    # --- 1. Normalise payment timestamp → date ---
    df["payment_date"] = df["payment_ts"].apply(parse_date)

    # --- 2. Cast amount → payment_amount ---
    df["payment_amount"] = pd.to_numeric(df["amount"], errors="coerce")

    # --- Reference sets / lookup from fact_order ---
    # Map order_key → (order_status, gross_order_amount) for quick joins
    order_lookup = df_fact_order.set_index("order_key")[["order_status", "gross_order_amount"]]
    valid_order_keys = set(order_lookup.index)

    # --- 3. Flag: orphan_payment (DQ009) ---
    df["orphan_payment"] = ~df["order_id"].isin(valid_order_keys)
    for _, row in df[df["orphan_payment"]].iterrows():
        log_dq(
            TABLE, row["payment_id"], "DQ009",
            f"order_id '{row['order_id']}' not found in fact_order",
        )

    # --- 4. Flag: amount_mismatch (DQ010) ---
    # Join order_status and gross_order_amount onto payments (non-orphans only).
    df = df.join(order_lookup, on="order_id", how="left")

    # Mismatch condition: completed order + settled payment + amounts differ.
    # Round to 2 dp to guard against float precision noise.
    completed_settled = (
        (df["order_status"].str.lower() == "completed")
        & (df["payment_status"].str.lower() == "settled")
    )
    amounts_differ = (
        df["payment_amount"].round(2) != df["gross_order_amount"].round(2)
    )
    df["amount_mismatch"] = completed_settled & amounts_differ & ~df["orphan_payment"]

    for _, row in df[df["amount_mismatch"]].iterrows():
        log_dq(
            TABLE, row["payment_id"], "DQ010",
            f"Amount mismatch on {row['order_id']}: "
            f"payment {row['payment_amount']:.2f} vs order_total {row['gross_order_amount']:.2f}",
        )

    # --- 5. Completed orders with no payment at all (DQ010) ---
    paid_order_ids = set(df["order_id"])
    unpaid = df_fact_order[
        (df_fact_order["order_status"].str.lower() == "completed")
        & (~df_fact_order["order_key"].isin(paid_order_ids))
    ]
    for _, row in unpaid.iterrows():
        log_dq(
            "fact_order", row["order_key"], "DQ010",
            f"Completed order has no corresponding payment record",
        )

    # --- Build output frame ---
    df["payment_key"] = df["payment_id"]
    df["order_key"]   = df["order_id"]

    output = df[[
        "payment_key",
        "order_key",
        "payment_date",
        "payment_method",
        "payment_status",
        "payment_amount",
        "orphan_payment",
        "amount_mismatch",
    ]]

    # --- Write to SQLite ---
    output.to_sql(TABLE, conn, if_exists="replace", index=False)
    conn.commit()

    # --- Summary ---
    unpaid_count = len(unpaid)
    print(f"[{TABLE}] Rows written: {len(output)}")
    for col in ("orphan_payment", "amount_mismatch"):
        count = int(output[col].sum())
        if count:
            print(f"  {col}: {count} row(s) flagged")
    if unpaid_count:
        print(f"  completed orders with no payment: {unpaid_count} (logged to fact_order as DQ010)")


# ---------------------------------------------------------------------------
# fact_customer_issue
# ---------------------------------------------------------------------------

def build_fact_customer_issue(
    df_raw: pd.DataFrame,
    conn: sqlite3.Connection,
) -> None:
    """
    Clean the raw support_tickets DataFrame and write it to
    fact_customer_issue in SQLite.

    Cleaning steps:
      1. Parse created_ts via parse_date(); set to None on failure.

    DQ flags (boolean columns on every row):
      invalid_timestamp    — created_ts could not be parsed          (DQ011)
      invalid_customer_ref — customer_id absent from dim_customer    (DQ012)

    Output columns:
      ticket_id, customer_key, created_date, channel, issue_category,
      sentiment, description, invalid_timestamp, invalid_customer_ref
    """
    TABLE = "fact_customer_issue"
    df = df_raw.copy()

    # --- 1. Parse timestamp; flag rows where it fails ---
    df["parsed_ts"] = df["created_ts"].apply(parse_date)
    df["invalid_timestamp"] = df["parsed_ts"].isna()

    for _, row in df[df["invalid_timestamp"]].iterrows():
        log_dq(
            TABLE, row["ticket_id"], "DQ011",
            f"Unparseable created_ts: '{row['created_ts']}'",
        )

    # --- 2. Validate customer_id against dim_customer ---
    valid_customer_keys = set(
        pd.read_sql("SELECT customer_key FROM dim_customer", conn)["customer_key"]
    )
    df["invalid_customer_ref"] = ~df["customer_id"].isin(valid_customer_keys)

    for _, row in df[df["invalid_customer_ref"]].iterrows():
        log_dq(
            TABLE, row["ticket_id"], "DQ012",
            f"customer_id '{row['customer_id']}' not found in dim_customer",
        )

    # --- Build output frame ---
    df["customer_key"]  = df["customer_id"]
    df["created_date"]  = df["parsed_ts"]
    df["issue_category"] = df["category"]

    output = df[[
        "ticket_id",
        "customer_key",
        "created_date",
        "channel",
        "issue_category",
        "sentiment",
        "description",
        "invalid_timestamp",
        "invalid_customer_ref",
    ]]

    # --- Write to SQLite ---
    output.to_sql(TABLE, conn, if_exists="replace", index=False)
    conn.commit()

    # --- Summary ---
    print(f"[{TABLE}] Rows written: {len(output)}")
    for col in ("invalid_timestamp", "invalid_customer_ref"):
        count = int(output[col].sum())
        if count:
            print(f"  {col}: {count} row(s) flagged")


def load_raw() -> dict[str, pd.DataFrame]:
    """
    Read every raw source file into a pandas DataFrame.

    Returns a dict keyed by logical dataset name:
        {
            "customers":       DataFrame,
            "orders":          DataFrame,
            "payments":        DataFrame,
            "products":        DataFrame,
            "support_tickets": DataFrame,
        }

    The JSONL file is parsed line-by-line so malformed lines do not
    abort the entire load — they are skipped with a printed warning.
    All values are left as-is; cleaning happens in the per-table
    ingest functions that follow.
    """
    frames: dict[str, pd.DataFrame] = {}

    for name, filename in _RAW_FILES.items():
        path = RAW_DIR / filename

        if not path.exists():
            print(f"[load_raw] WARNING: {filename} not found, skipping '{name}'")
            continue

        if filename.endswith(".jsonl"):
            records = []
            with path.open(encoding="utf-8") as fh:
                for lineno, line in enumerate(fh, start=1):
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        records.append(json.loads(line))
                    except json.JSONDecodeError as exc:
                        print(f"[load_raw] WARNING: {filename} line {lineno} skipped — {exc}")
            frames[name] = pd.DataFrame(records)
        else:
            frames[name] = pd.read_csv(path, dtype=str)  # dtype=str preserves raw values

        print(f"[load_raw] Loaded '{name}': {len(frames[name])} rows")

    return frames


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main() -> None:
    frames = load_raw()
    conn   = get_connection()

    print()

    # --- Dimensions first (facts depend on them for ref lookups) ---
    build_dim_customer(frames["customers"], conn)
    build_dim_product(frames["products"],   conn)

    # --- Facts in dependency order ---
    df_dim_customer = pd.read_sql("SELECT * FROM dim_customer", conn)
    df_dim_product  = pd.read_sql("SELECT * FROM dim_product",  conn)
    build_fact_order(frames["orders"], df_dim_customer, df_dim_product, conn)

    df_fact_order = pd.read_sql("SELECT * FROM fact_order", conn)
    build_fact_payment(frames["payments"], df_fact_order, conn)

    build_fact_customer_issue(frames["support_tickets"], conn)

    # --- Persist DQ log ---
    if dq_issues:
        pd.DataFrame(dq_issues).to_sql("dq_log", conn, if_exists="replace", index=False)
        conn.commit()

    # --- Final summary ---
    tables = [
        "dim_customer", "dim_product",
        "fact_order", "fact_payment", "fact_customer_issue", "dq_log",
    ]
    print()
    print("=" * 52)
    print("  INGEST COMPLETE")
    print("=" * 52)
    print(f"  {'Table':<28} {'Rows':>6}")
    print(f"  {'-'*28} {'-'*6}")
    for t in tables:
        count = conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        print(f"  {t:<28} {count:>6}")

    print()
    print(f"  {'DQ Rule':<10} {'Issues':>6}")
    print(f"  {'-'*10} {'-'*6}")
    if dq_issues:
        rule_counts: dict[str, int] = {}
        for issue in dq_issues:
            rule_counts[issue["rule_id"]] = rule_counts.get(issue["rule_id"], 0) + 1
        for rule_id in sorted(rule_counts):
            print(f"  {rule_id:<10} {rule_counts[rule_id]:>6}")
        print(f"  {'TOTAL':<10} {len(dq_issues):>6}")
    else:
        print("  No DQ issues found.")
    print("=" * 52)

    conn.close()


if __name__ == "__main__":
    main()
