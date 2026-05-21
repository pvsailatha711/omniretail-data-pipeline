# quality_checks.py — data quality report
# Reads from the curated SQLite database and dq_log; produces a
# human-readable Markdown report in outputs/data_quality_report.md and prints it
# to the console.  No cleaning logic lives here.

import sqlite3
import textwrap
from pathlib import Path

import pandas as pd

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

ROOT_DIR       = Path(__file__).resolve().parents[1]
DB_PATH        = ROOT_DIR / "outputs" / "curated.sqlite"
REPORT_MD      = ROOT_DIR / "outputs" / "data_quality_report.md"
EXCEPTIONS_CSV = ROOT_DIR / "outputs" / "exceptions.csv"
_DQ_RULES_CSV  = (
    ROOT_DIR / "input_data"
    / "Agentic_Data_Management_Take_Home_Candidate_Pack_input_data_data_quality_rules.csv"
)

# Suggested remediation action per rule ID (DQ013 is not in the spec CSV).
_SUGGESTED_ACTIONS: dict[str, str] = {
    "DQ001": "Discard duplicate; retain first occurrence",
    "DQ002": "Obtain email from customer; leave NULL until resolved",
    "DQ003": "Standardise country and state values to canonical form",
    "DQ004": "Discard duplicate order; retain first occurrence",
    "DQ005": "Flag order; investigate missing customer in source system",
    "DQ006": "Flag order; verify product reference with source system",
    "DQ007": "Flag order for manual review; verify quantity with operations team",
    "DQ008": "Flag order; reconcile gross_order_amount with quantity × unit_price",
    "DQ009": "Flag payment as orphan; investigate missing order reference",
    "DQ010": "Flag for reconciliation; investigate payment / order amount discrepancy",
    "DQ011": "Flag ticket; obtain valid timestamp from source system",
    "DQ012": "Flag ticket; investigate missing customer reference",
    "DQ013": "Retain both records; manual review recommended before merging",
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _connect() -> sqlite3.Connection:
    if not DB_PATH.exists():
        raise FileNotFoundError(
            f"Database not found at {DB_PATH}. Run 'python pipeline.py' first."
        )
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _rows(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> list[sqlite3.Row]:
    return conn.execute(sql, params).fetchall()


def _md_table(rows: list[sqlite3.Row], headers: list[str]) -> str:
    """Render a list of sqlite3.Row objects as a Markdown table."""
    if not rows:
        return "_No records found._\n"

    # Column widths: max of header length and longest cell value
    widths = [len(h) for h in headers]
    str_rows = []
    for row in rows:
        cells = [str(row[h]) if row[h] is not None else "—" for h in headers]
        str_rows.append(cells)
        for i, cell in enumerate(cells):
            widths[i] = max(widths[i], len(cell))

    def fmt_row(cells):
        return "| " + " | ".join(c.ljust(widths[i]) for i, c in enumerate(cells)) + " |"

    sep = "| " + " | ".join("-" * w for w in widths) + " |"
    lines = [fmt_row(headers), sep] + [fmt_row(r) for r in str_rows]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Report sections
# ---------------------------------------------------------------------------

def section_dq_summary(conn: sqlite3.Connection) -> str:
    lines = ["## 1. Data Quality Issue Summary\n"]

    # Issues per table
    lines.append("### By Table\n")
    rows = _rows(conn, """
        SELECT "table"        AS table_name,
               COUNT(*)       AS total_issues
        FROM   dq_log
        GROUP  BY "table"
        ORDER  BY total_issues DESC
    """)
    lines.append(_md_table(rows, ["table_name", "total_issues"]))

    # Issues per rule
    lines.append("### By Rule\n")
    rows = _rows(conn, """
        SELECT rule_id,
               COUNT(*)  AS occurrences,
               -- pick the first description as a representative label
               MIN(description) AS example_description
        FROM   dq_log
        GROUP  BY rule_id
        ORDER  BY rule_id
    """)
    lines.append(_md_table(rows, ["rule_id", "occurrences", "example_description"]))

    return "\n".join(lines)


def section_flagged_orders(conn: sqlite3.Connection) -> str:
    lines = ["## 2. Flagged Orders (fact_order)\n"]

    rows = _rows(conn, """
        SELECT order_key,
               customer_key,
               product_key,
               order_date,
               order_status,
               gross_order_amount,
               CASE WHEN invalid_customer_ref  = 1 THEN 'invalid_customer_ref '  ELSE '' END ||
               CASE WHEN invalid_product_ref   = 1 THEN 'invalid_product_ref '   ELSE '' END ||
               CASE WHEN inactive_product_used = 1 THEN 'inactive_product_used ' ELSE '' END ||
               CASE WHEN suspicious_quantity   = 1 THEN 'suspicious_quantity '   ELSE '' END ||
               CASE WHEN dq008_mismatch        = 1 THEN 'dq008_mismatch'         ELSE '' END
                   AS flags_set
        FROM   fact_order
        WHERE  invalid_customer_ref  = 1
            OR invalid_product_ref   = 1
            OR inactive_product_used = 1
            OR suspicious_quantity   = 1
            OR dq008_mismatch        = 1
        ORDER  BY order_key
    """)

    if rows:
        lines.append(
            f"**{len(rows)} order(s)** contain at least one data quality flag.\n"
        )
    lines.append(_md_table(rows, [
        "order_key", "customer_key", "product_key",
        "order_date", "order_status", "gross_order_amount", "flags_set",
    ]))

    return "\n".join(lines)


def section_flagged_payments(conn: sqlite3.Connection) -> str:
    lines = ["## 3. Flagged Payments (fact_payment)\n"]

    rows = _rows(conn, """
        SELECT payment_key,
               order_key,
               payment_date,
               payment_method,
               payment_status,
               payment_amount,
               CASE WHEN orphan_payment  = 1 THEN 'orphan_payment'  ELSE '' END ||
               CASE WHEN amount_mismatch = 1 THEN 'amount_mismatch' ELSE '' END
                   AS flags_set
        FROM   fact_payment
        WHERE  orphan_payment = 1 OR amount_mismatch = 1
        ORDER  BY payment_key
    """)

    if rows:
        lines.append(
            f"**{len(rows)} payment(s)** contain at least one data quality flag.\n"
        )
    lines.append(_md_table(rows, [
        "payment_key", "order_key", "payment_date",
        "payment_method", "payment_status", "payment_amount", "flags_set",
    ]))

    # Also show amount-mismatch detail: payment vs gross_order_amount side by side
    mismatch_rows = _rows(conn, """
        SELECT fp.payment_key,
               fp.order_key,
               fp.payment_amount,
               fo.gross_order_amount       AS gross_order_amount,
               ROUND(fo.gross_order_amount - fp.payment_amount, 2) AS shortfall
        FROM   fact_payment fp
        JOIN   fact_order   fo ON fp.order_key = fo.order_key
        WHERE  fp.amount_mismatch = 1
    """)
    if mismatch_rows:
        lines.append("### Amount Mismatch Detail\n")
        lines.append(_md_table(mismatch_rows, [
            "payment_key", "order_key", "payment_amount", "gross_order_amount", "shortfall",
        ]))

    # Completed orders with no payment
    unpaid_rows = _rows(conn, """
        SELECT fo.order_key,
               fo.customer_key,
               fo.order_date,
               fo.gross_order_amount,
               dl.description
        FROM   fact_order fo
        JOIN   dq_log     dl ON dl.record_id = fo.order_key
                             AND dl.rule_id   = 'DQ010'
                             AND dl."table"   = 'fact_order'
        ORDER  BY fo.order_key
    """)
    if unpaid_rows:
        lines.append("### Completed Orders With No Payment\n")
        lines.append(_md_table(unpaid_rows, [
            "order_key", "customer_key", "order_date", "gross_order_amount", "description",
        ]))

    return "\n".join(lines)


def section_flagged_tickets(conn: sqlite3.Connection) -> str:
    lines = ["## 4. Flagged Support Tickets (fact_customer_issue)\n"]

    rows = _rows(conn, """
        SELECT ticket_id,
               customer_key,
               created_date,
               channel,
               issue_category,
               CASE WHEN invalid_timestamp    = 1 THEN 'invalid_timestamp '    ELSE '' END ||
               CASE WHEN invalid_customer_ref = 1 THEN 'invalid_customer_ref'  ELSE '' END
                   AS flags_set,
               description
        FROM   fact_customer_issue
        WHERE  invalid_timestamp = 1 OR invalid_customer_ref = 1
        ORDER  BY ticket_id
    """)

    if rows:
        lines.append(
            f"**{len(rows)} ticket(s)** contain at least one data quality flag.\n"
        )
    lines.append(_md_table(rows, [
        "ticket_id", "customer_key", "created_date",
        "channel", "issue_category", "flags_set", "description",
    ]))

    return "\n".join(lines)


def section_suspected_duplicates(conn: sqlite3.Connection) -> str:
    lines = ["## 5. Suspected Duplicate Customers (dim_customer)\n"]

    rows = _rows(conn, """
        SELECT customer_key,
               full_name,
               email,
               phone,
               standard_state,
               loyalty_tier,
               signup_date
        FROM   dim_customer
        WHERE  duplicate_resolution_flag = 1
        ORDER  BY phone, customer_key
    """)

    if rows:
        lines.append(
            f"**{len(rows)} customer(s)** share the same full name and phone number "
            f"under different customer IDs. Both records are retained; manual review "
            f"is recommended before merging.\n"
        )
    lines.append(_md_table(rows, [
        "customer_key", "full_name", "email",
        "phone", "standard_state", "loyalty_tier", "signup_date",
    ]))

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# exceptions.csv export
# ---------------------------------------------------------------------------

def export_exceptions_csv(conn: sqlite3.Connection) -> None:
    """
    Write outputs/exceptions.csv with the spec-required columns:
      rule_id, dataset, record_key, severity, issue_description, suggested_action

    Severity comes from data_quality_rules.csv (provided with the exercise).
    suggested_action is mapped from _SUGGESTED_ACTIONS above.
    DQ013 (suspected duplicate) is not in the spec CSV, so its severity is
    hardcoded to 'Medium'.
    """
    dq_df = pd.read_sql(
        """
        SELECT rule_id,
               "table"      AS dataset,
               record_id    AS record_key,
               description  AS issue_description
        FROM   dq_log
        ORDER  BY rule_id, record_id
        """,
        conn,
    )

    # Load severity from the provided rules CSV
    if _DQ_RULES_CSV.exists():
        rules_df = pd.read_csv(_DQ_RULES_CSV, dtype=str)[["rule_id", "severity"]]
    else:
        rules_df = pd.DataFrame(columns=["rule_id", "severity"])

    # DQ013 is not in the spec CSV — add it explicitly
    if "DQ013" not in rules_df["rule_id"].values:
        rules_df = pd.concat(
            [rules_df, pd.DataFrame([{"rule_id": "DQ013", "severity": "Medium"}])],
            ignore_index=True,
        )

    merged = dq_df.merge(rules_df, on="rule_id", how="left")
    merged["suggested_action"] = (
        merged["rule_id"].map(_SUGGESTED_ACTIONS).fillna("Review and resolve manually")
    )

    output = merged[["rule_id", "dataset", "record_key", "severity", "issue_description", "suggested_action"]]

    EXCEPTIONS_CSV.parent.mkdir(parents=True, exist_ok=True)
    output.to_csv(EXCEPTIONS_CSV, index=False)
    print(f"Exceptions exported -> {EXCEPTIONS_CSV}  ({len(output)} rows)")


# ---------------------------------------------------------------------------
# Orchestrator
# ---------------------------------------------------------------------------

def build_report() -> str:
    conn = _connect()

    # Table row counts for the header overview
    tables = [
        "dim_customer", "dim_product",
        "fact_order", "fact_payment", "fact_customer_issue", "dq_log",
    ]
    count_rows = []
    for t in tables:
        n = conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        count_rows.append({"table_name": t, "row_count": n})

    total_issues = conn.execute("SELECT COUNT(*) FROM dq_log").fetchone()[0]

    header = textwrap.dedent(f"""\
        # OmniRetail — Data Quality Report

        **Pipeline:** customer-360 & order reconciliation
        **Database:** `{DB_PATH.name}`

        ## Curated Table Overview

        | Table | Rows |
        |-------|-----:|
    """)
    for r in count_rows:
        header += f"| {r['table_name']} | {r['row_count']} |\n"
    header += f"\n**Total DQ issues logged: {total_issues}**\n"

    sections = [
        header,
        section_dq_summary(conn),
        section_flagged_orders(conn),
        section_flagged_payments(conn),
        section_flagged_tickets(conn),
        section_suspected_duplicates(conn),
    ]

    conn.close()
    return "\n\n---\n\n".join(sections)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main() -> None:
    report = build_report()

    # Write to file
    REPORT_MD.parent.mkdir(parents=True, exist_ok=True)
    REPORT_MD.write_text(report, encoding="utf-8")

    # Print to console
    print(report)
    print(f"\nReport written to {REPORT_MD}")

    # Export spec-compliant exceptions.csv
    conn = _connect()
    export_exceptions_csv(conn)
    conn.close()


if __name__ == "__main__":
    main()
