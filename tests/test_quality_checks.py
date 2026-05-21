"""
Pytest test suite for the OmniRetail pipeline.

Covers 29 checks organised into five classes:
  - TestRowCounts
  - TestReferentialIntegrity
  - TestPaymentReconciliation
  - TestDQ008AndDQ013
  - TestParseDateEdgeCases

Run from the project root:
    pytest tests/test_quality_checks.py -v
"""

import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.transform import parse_date  # noqa: E402

ROOT_DIR = Path(__file__).resolve().parents[1]
DB_PATH  = ROOT_DIR / "outputs" / "curated.sqlite"


# ---------------------------------------------------------------------------
# Shared fixtures
# ---------------------------------------------------------------------------

@pytest.fixture(scope="session")
def conn():
    if not DB_PATH.exists():
        pytest.skip(
            f"Database not found at {DB_PATH}. "
            "Run 'python src/pipeline.py' before running tests."
        )
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    yield connection
    connection.close()


def scalar(connection, sql: str, params: tuple = ()):
    return connection.execute(sql, params).fetchone()[0]


# ---------------------------------------------------------------------------
# 1. Row Counts  (6 checks)
# ---------------------------------------------------------------------------

EXPECTED_COUNTS = {
    "dim_customer":        19,
    "dim_product":         12,
    "fact_order":          30,
    "fact_payment":        30,
    "fact_customer_issue": 10,
    "dq_log":              15,   # 14 original + 1 DQ008 (O1021 order_total mismatch)
}


class TestRowCounts:
    @pytest.mark.parametrize("table,expected", EXPECTED_COUNTS.items())
    def test_table_row_count(self, conn, table, expected):
        actual = scalar(conn, f"SELECT COUNT(*) FROM {table}")
        assert actual == expected, f"{table}: expected {expected} rows, got {actual}"


# ---------------------------------------------------------------------------
# 2. Referential Integrity  (5 checks)
# ---------------------------------------------------------------------------

class TestReferentialIntegrity:
    def test_fact_order_no_unexpected_orphan_customers(self, conn):
        orphans = scalar(conn, """
            SELECT COUNT(*) FROM fact_order fo
            WHERE  fo.customer_key NOT IN (SELECT customer_key FROM dim_customer)
              AND  fo.invalid_customer_ref = 0
        """)
        assert orphans == 0, f"{orphans} unexpected orphan customer ref(s) in fact_order"

    def test_fact_order_invalid_customer_refs_truly_missing(self, conn):
        incorrectly_flagged = scalar(conn, """
            SELECT COUNT(*) FROM fact_order fo
            WHERE  fo.invalid_customer_ref = 1
              AND  fo.customer_key IN (SELECT customer_key FROM dim_customer)
        """)
        assert incorrectly_flagged == 0, (
            f"{incorrectly_flagged} row(s) flagged invalid_customer_ref=1 "
            "but customer_key IS present in dim_customer"
        )

    def test_fact_order_no_unexpected_orphan_products(self, conn):
        orphans = scalar(conn, """
            SELECT COUNT(*) FROM fact_order fo
            WHERE  fo.product_key NOT IN (SELECT product_key FROM dim_product)
              AND  fo.invalid_product_ref = 0
        """)
        assert orphans == 0, f"{orphans} unexpected orphan product ref(s) in fact_order"

    def test_fact_payment_orphans_are_flagged(self, conn):
        unflagged = scalar(conn, """
            SELECT COUNT(*) FROM fact_payment fp
            WHERE  fp.order_key NOT IN (SELECT order_key FROM fact_order)
              AND  fp.orphan_payment = 0
        """)
        assert unflagged == 0, f"{unflagged} orphan payment(s) not flagged with orphan_payment=1"

    def test_fact_customer_issue_orphan_refs_are_flagged(self, conn):
        unflagged = scalar(conn, """
            SELECT COUNT(*) FROM fact_customer_issue fci
            WHERE  fci.invalid_customer_ref = 0
              AND  fci.customer_key NOT IN (SELECT customer_key FROM dim_customer)
        """)
        assert unflagged == 0, (
            f"{unflagged} fact_customer_issue row(s) with missing customer_key "
            "not flagged as invalid_customer_ref=1"
        )


# ---------------------------------------------------------------------------
# 3. Payment Reconciliation  (3 checks)
# ---------------------------------------------------------------------------

class TestPaymentReconciliation:
    def test_no_undetected_amount_mismatches(self, conn):
        undetected = scalar(conn, """
            SELECT COUNT(*)
            FROM   fact_payment fp
            JOIN   fact_order   fo ON fo.order_key = fp.order_key
            WHERE  fp.payment_status  = 'settled'
              AND  fo.order_status    = 'completed'
              AND  fp.amount_mismatch = 0
              AND  ROUND(fp.payment_amount, 2) != ROUND(fo.gross_order_amount, 2)
        """)
        assert undetected == 0, (
            f"{undetected} settled+completed pair(s) have amount mismatches "
            "that are not flagged"
        )

    def test_pmt021_amount_mismatch_flagged(self, conn):
        flagged = scalar(conn, """
            SELECT COUNT(*) FROM fact_payment
            WHERE  payment_key = 'PMT021' AND amount_mismatch = 1
        """)
        assert flagged == 1, "PMT021 should have amount_mismatch=1 (44.00 vs 50.00) but flag is missing"

    def test_completed_orders_without_payment_logged_as_dq010(self, conn):
        entries = scalar(conn, """
            SELECT COUNT(*) FROM dq_log
            WHERE  rule_id = 'DQ010'
              AND  "table" = 'fact_order'
        """)
        assert entries >= 1, (
            f"Expected at least 1 DQ010 entry on fact_order in dq_log, found {entries}"
        )


# ---------------------------------------------------------------------------
# 5 (continued). parse_date Edge Cases  (15 checks)
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# 4b. DQ008 order-amount variance and DQ013 rule-ID alignment
# ---------------------------------------------------------------------------

class TestDQ008AndDQ013:
    def test_no_undetected_order_amount_variances(self, conn):
        undetected = scalar(conn, """
            SELECT COUNT(*) FROM fact_order
            WHERE  ABS(order_amount_variance) > 0.01
              AND  order_amount_variance IS NOT NULL
              AND  dq008_mismatch = 0
        """)
        assert undetected == 0, (
            f"{undetected} order(s) have a real amount variance but dq008_mismatch=0"
        )

    def test_dq008_flag_count_matches_log(self, conn):
        flagged = scalar(conn, "SELECT COUNT(*) FROM fact_order WHERE dq008_mismatch = 1")
        logged  = scalar(conn, "SELECT COUNT(*) FROM dq_log WHERE rule_id = 'DQ008'")
        assert flagged == logged, (
            f"fact_order.dq008_mismatch count ({flagged}) != DQ008 log entries ({logged})"
        )

    def test_dq013_has_two_entries_for_suspected_duplicates(self, conn):
        count = scalar(conn, "SELECT COUNT(*) FROM dq_log WHERE rule_id = 'DQ013'")
        assert count == 2, (
            f"Expected 2 DQ013 entries (Ava Patel C001 & C019), got {count}"
        )

    def test_dq003_not_used_in_log(self, conn):
        count = scalar(conn, "SELECT COUNT(*) FROM dq_log WHERE rule_id = 'DQ003'")
        assert count == 0, (
            f"DQ003 (country/state) should have 0 log entries; got {count}. "
            "Suspected duplicates must be logged as DQ013."
        )


# ---------------------------------------------------------------------------
# 5. parse_date Edge Cases  (15 checks)
# ---------------------------------------------------------------------------

PARSE_DATE_CASES = [
    ("2025-01-04",                "2025-01-04"),
    ("01/12/2025",                "2025-01-12"),
    ("2025/01/04",                "2025-01-04"),
    ("01-12-2025",                "2025-01-12"),
    ("2025-03-01 10:15:00",       "2025-03-01"),
    ("2025-03-01 10:15",          "2025-03-01"),
    ("03/02/2025 14:20",          "2025-03-02"),
    ("2025/03/03 09:00",          "2025-03-03"),
    ("05-06-2025 16:30",          "2025-05-06"),
    ("2025-03-02T11:00:00",       "2025-03-02"),
    ("2025-03-05T16:45:00Z",      "2025-03-05"),
    ("2025-03-02T11:00:00+05:30", "2025-03-02"),
    ("bad_timestamp",              None),
    ("",                           None),
    (None,                         None),
]


class TestParseDateEdgeCases:
    @pytest.mark.parametrize("raw,expected", PARSE_DATE_CASES)
    def test_parse_date(self, raw, expected):
        result = parse_date(raw)
        assert result == expected, f"parse_date({raw!r}): expected {expected!r}, got {result!r}"
