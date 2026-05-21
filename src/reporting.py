# reporting.py — business analytics report
# Executes plain SQL queries against the curated SQLite database and
# writes a Business Analytics report to outputs/business_answers.md.
# All answers come from SQL — nothing is hardcoded.

import sqlite3
from pathlib import Path

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

ROOT_DIR         = Path(__file__).resolve().parents[1]
DB_PATH          = ROOT_DIR / "outputs" / "curated.sqlite"
BUSINESS_ANSWERS = ROOT_DIR / "outputs" / "business_answers.md"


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


def _rows(conn: sqlite3.Connection, sql: str) -> list[sqlite3.Row]:
    return conn.execute(sql).fetchall()


def _md_table(rows: list[sqlite3.Row], headers: list[str]) -> str:
    """Render sqlite3.Row objects as a Markdown table."""
    if not rows:
        return "_No records found._\n"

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
# Q1 — Completed revenue by month
# ---------------------------------------------------------------------------

def q1_revenue_by_month(conn: sqlite3.Connection) -> str:
    rows = _rows(conn, """
        SELECT strftime('%Y-%m', fo.order_date)  AS order_month,
               COUNT(DISTINCT fo.order_key)      AS completed_orders,
               ROUND(SUM(fo.gross_order_amount), 2)     AS settled_revenue
        FROM   fact_order   fo
        JOIN   fact_payment fp ON fp.order_key      = fo.order_key
                               AND fp.payment_status = 'settled'
        WHERE  fo.order_status = 'completed'
        GROUP  BY order_month
        ORDER  BY order_month
    """)

    lines = [
        "### Q1 — Completed Revenue by Month\n",
        "_Only orders with `order_status = completed` and a matching `settled` payment._\n",
        _md_table(rows, ["order_month", "completed_orders", "settled_revenue"]),
    ]

    if rows:
        total = sum(r["settled_revenue"] for r in rows)
        lines.append(f"**Total settled revenue across all months: ${total:,.2f}**\n")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Q2 — Top 10 customers by completed order value
# ---------------------------------------------------------------------------

def q2_top_customers(conn: sqlite3.Connection) -> str:
    rows = _rows(conn, """
        SELECT dc.customer_key,
               dc.full_name,
               COUNT(fo.order_key)           AS completed_orders,
               ROUND(SUM(fo.gross_order_amount), 2) AS total_spend,
               dc.loyalty_tier
        FROM   fact_order   fo
        JOIN   dim_customer dc ON dc.customer_key = fo.customer_key
        WHERE  fo.order_status = 'completed'
        GROUP  BY dc.customer_key, dc.full_name, dc.loyalty_tier
        ORDER  BY total_spend DESC, dc.customer_key ASC
        LIMIT  10
    """)

    lines = [
        "### Q2 — Top 10 Customers by Completed Order Value\n",
        _md_table(rows, [
            "customer_key", "full_name", "completed_orders", "total_spend", "loyalty_tier",
        ]),
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Q3 — Orders with exceptions
# ---------------------------------------------------------------------------

def q3_order_exceptions(conn: sqlite3.Connection) -> str:
    # Fact-order level flags
    order_flag_rows = _rows(conn, """
        SELECT fo.order_key,
               fo.customer_key,
               fo.product_key,
               fo.order_date,
               fo.order_status,
               fo.gross_order_amount,
               TRIM(
                   CASE WHEN fo.invalid_customer_ref  = 1 THEN 'invalid_customer_ref | '  ELSE '' END ||
                   CASE WHEN fo.invalid_product_ref   = 1 THEN 'invalid_product_ref | '   ELSE '' END ||
                   CASE WHEN fo.inactive_product_used = 1 THEN 'inactive_product_used | ' ELSE '' END ||
                   CASE WHEN fo.suspicious_quantity   = 1 THEN 'suspicious_quantity | '   ELSE '' END ||
                   CASE WHEN fp.amount_mismatch       = 1 THEN 'amount_mismatch | '       ELSE '' END ||
                   CASE WHEN fp.orphan_payment        IS NULL
                             AND fo.order_status = 'completed'
                             AND fp.order_key    IS NULL     THEN 'no_payment | '          ELSE '' END,
                   '| '
               ) AS exception_reason
        FROM   fact_order fo
        LEFT JOIN fact_payment fp ON fp.order_key = fo.order_key
        WHERE  fo.invalid_customer_ref  = 1
            OR fo.invalid_product_ref   = 1
            OR fo.inactive_product_used = 1
            OR fo.suspicious_quantity   = 1
            OR fp.amount_mismatch       = 1
            OR (fo.order_status = 'completed' AND fp.order_key IS NULL)
        ORDER  BY fo.order_key
    """)

    lines = [
        "### Q3 — Orders With Exceptions\n",
        f"**{len(order_flag_rows)} order(s)** have at least one exception.\n",
        _md_table(order_flag_rows, [
            "order_key", "customer_key", "product_key",
            "order_date", "order_status", "gross_order_amount", "exception_reason",
        ]),
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Q4 — States with highest completed revenue
# ---------------------------------------------------------------------------

def q4_revenue_by_state(conn: sqlite3.Connection) -> str:
    rows = _rows(conn, """
        SELECT shipping_state,
               COUNT(order_key)              AS completed_orders,
               ROUND(SUM(gross_order_amount), 2)   AS total_revenue
        FROM   fact_order
        WHERE  order_status = 'completed'
        GROUP  BY shipping_state
        ORDER  BY total_revenue DESC
    """)

    lines = [
        "### Q4 — Completed Revenue by Shipping State\n",
        _md_table(rows, ["shipping_state", "completed_orders", "total_revenue"]),
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Q5 — Negative support tickets vs flagged orders/payments
# ---------------------------------------------------------------------------

def q5_sentiment_vs_exceptions(conn: sqlite3.Connection) -> str:
    # Customers with at least one negative-sentiment ticket
    # who also appear in a flagged order or flagged payment
    overlap_rows = _rows(conn, """
        WITH negative_customers AS (
            SELECT DISTINCT customer_key
            FROM   fact_customer_issue
            WHERE  sentiment = 'negative'
        ),
        flagged_order_customers AS (
            SELECT DISTINCT customer_key,
                   'flagged_order' AS exception_source,
                   order_key       AS exception_ref,
                   TRIM(
                       CASE WHEN invalid_customer_ref  = 1 THEN 'invalid_customer_ref | '  ELSE '' END ||
                       CASE WHEN invalid_product_ref   = 1 THEN 'invalid_product_ref | '   ELSE '' END ||
                       CASE WHEN inactive_product_used = 1 THEN 'inactive_product_used | ' ELSE '' END ||
                       CASE WHEN suspicious_quantity   = 1 THEN 'suspicious_quantity | '   ELSE '' END,
                       '| '
                   ) AS exception_detail
            FROM   fact_order
            WHERE  invalid_customer_ref  = 1
               OR  invalid_product_ref   = 1
               OR  inactive_product_used = 1
               OR  suspicious_quantity   = 1
        ),
        flagged_payment_customers AS (
            SELECT DISTINCT fo.customer_key,
                   'flagged_payment'    AS exception_source,
                   fp.payment_key       AS exception_ref,
                   TRIM(
                       CASE WHEN fp.orphan_payment  = 1 THEN 'orphan_payment | '  ELSE '' END ||
                       CASE WHEN fp.amount_mismatch = 1 THEN 'amount_mismatch | ' ELSE '' END,
                       '| '
                   ) AS exception_detail
            FROM   fact_payment fp
            JOIN   fact_order   fo ON fo.order_key = fp.order_key
            WHERE  fp.orphan_payment = 1 OR fp.amount_mismatch = 1
        ),
        all_exceptions AS (
            SELECT * FROM flagged_order_customers
            UNION ALL
            SELECT * FROM flagged_payment_customers
        )
        SELECT nc.customer_key,
               dc.full_name,
               ae.exception_source,
               ae.exception_ref,
               ae.exception_detail,
               -- count of negative tickets for this customer
               (SELECT COUNT(*) FROM fact_customer_issue fci
                WHERE  fci.customer_key = nc.customer_key
                  AND  fci.sentiment    = 'negative') AS negative_tickets
        FROM   negative_customers nc
        JOIN   all_exceptions  ae ON ae.customer_key  = nc.customer_key
        LEFT JOIN dim_customer dc ON dc.customer_key  = nc.customer_key
        ORDER  BY nc.customer_key, ae.exception_source
    """)

    # Customers with negative tickets but no flagged exceptions
    clean_rows = _rows(conn, """
        WITH negative_customers AS (
            SELECT DISTINCT customer_key
            FROM   fact_customer_issue
            WHERE  sentiment = 'negative'
        ),
        excepted_customers AS (
            SELECT DISTINCT customer_key FROM fact_order
            WHERE  invalid_customer_ref=1 OR invalid_product_ref=1
                OR inactive_product_used=1 OR suspicious_quantity=1
            UNION
            SELECT DISTINCT fo.customer_key
            FROM   fact_payment fp
            JOIN   fact_order   fo ON fo.order_key = fp.order_key
            WHERE  fp.orphan_payment=1 OR fp.amount_mismatch=1
        )
        SELECT COUNT(*) AS negative_only_customers
        FROM   negative_customers
        WHERE  customer_key NOT IN (SELECT customer_key FROM excepted_customers)
    """)

    negative_only = clean_rows[0]["negative_only_customers"] if clean_rows else 0

    lines = [
        "### Q5 — Negative Support Tickets vs Order / Payment Exceptions\n",
        "_Customers who filed at least one negative-sentiment ticket "
        "and also appear in a flagged order or payment._\n",
    ]

    if overlap_rows:
        lines.append(
            f"**{len(overlap_rows)} overlap record(s)** found — "
            f"{negative_only} customer(s) with negative tickets had no flagged exceptions.\n"
        )
        lines.append(_md_table(overlap_rows, [
            "customer_key", "full_name", "exception_source",
            "exception_ref", "exception_detail", "negative_tickets",
        ]))
        lines.append(
            "> **Observation:** Customers appearing here have both a complaint on record "
            "and a data or payment exception. These are the highest-priority records "
            "for the reconciliation team to investigate.\n"
        )
    else:
        lines.append(
            "_No overlap found between negative-sentiment customers "
            "and flagged orders / payments._\n"
        )

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Orchestrator
# ---------------------------------------------------------------------------

def build_analytics_section() -> str:
    conn = _connect()

    sections = [
        "# OmniRetail — Business Analytics\n",
        q1_revenue_by_month(conn),
        q2_top_customers(conn),
        q3_order_exceptions(conn),
        q4_revenue_by_state(conn),
        q5_sentiment_vs_exceptions(conn),
    ]

    conn.close()
    return "\n\n---\n\n".join(sections)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main() -> None:
    analytics = build_analytics_section()

    BUSINESS_ANSWERS.parent.mkdir(parents=True, exist_ok=True)
    BUSINESS_ANSWERS.write_text(analytics, encoding="utf-8")
    print(f"\nBusiness answers written to {BUSINESS_ANSWERS}")


if __name__ == "__main__":
    main()
