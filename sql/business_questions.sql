-- business_questions.sql
-- Five analytical queries that answer the OmniRetail business questions.
-- All queries run against the curated tables in omniretail.db.
-- Execute with: sqlite3 outputs/curated.sqlite < sql/business_questions.sql

-- ---------------------------------------------------------------------------
-- Q1: Completed revenue by month
-- Only orders that are 'completed' with a matching 'settled' payment.
-- ---------------------------------------------------------------------------

SELECT strftime('%Y-%m', fo.order_date)  AS order_month,
       COUNT(DISTINCT fo.order_key)      AS completed_orders,
       ROUND(SUM(fo.gross_order_amount), 2)     AS settled_revenue
FROM   fact_order   fo
JOIN   fact_payment fp ON  fp.order_key      = fo.order_key
                       AND fp.payment_status = 'settled'
WHERE  fo.order_status = 'completed'
GROUP  BY order_month
ORDER  BY order_month;

-- ---------------------------------------------------------------------------
-- Q2: Top 10 customers by completed order value
-- ---------------------------------------------------------------------------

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
LIMIT  10;

-- ---------------------------------------------------------------------------
-- Q3: All orders with exceptions
-- Covers order-level flags, payment mismatches, and missing payments.
-- ---------------------------------------------------------------------------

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
           CASE WHEN fo.order_status = 'completed'
                     AND fp.order_key IS NULL     THEN 'no_payment | '            ELSE '' END,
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
ORDER  BY fo.order_key;

-- ---------------------------------------------------------------------------
-- Q4: States ranked by completed revenue
-- ---------------------------------------------------------------------------

SELECT shipping_state,
       COUNT(order_key)            AS completed_orders,
       ROUND(SUM(gross_order_amount), 2)  AS total_revenue
FROM   fact_order
WHERE  order_status = 'completed'
GROUP  BY shipping_state
ORDER  BY total_revenue DESC;

-- ---------------------------------------------------------------------------
-- Q5: Customers with negative support tickets who also have flagged
--     orders or payments (highest-priority reconciliation targets)
-- ---------------------------------------------------------------------------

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
           'flagged_payment' AS exception_source,
           fp.payment_key    AS exception_ref,
           TRIM(
               CASE WHEN fp.orphan_payment  = 1 THEN 'orphan_payment | '  ELSE '' END ||
               CASE WHEN fp.amount_mismatch = 1 THEN 'amount_mismatch | ' ELSE '' END,
               '| '
           ) AS exception_detail
    FROM   fact_payment fp
    JOIN   fact_order   fo ON fo.order_key = fp.order_key
    WHERE  fp.orphan_payment = 1 OR fp.amount_mismatch = 1
)
SELECT nc.customer_key,
       dc.full_name,
       ae.exception_source,
       ae.exception_ref,
       ae.exception_detail,
       (SELECT COUNT(*)
        FROM   fact_customer_issue fci
        WHERE  fci.customer_key = nc.customer_key
          AND  fci.sentiment    = 'negative') AS negative_tickets
FROM   negative_customers nc
JOIN   (SELECT * FROM flagged_order_customers
        UNION ALL
        SELECT * FROM flagged_payment_customers) ae ON ae.customer_key = nc.customer_key
LEFT JOIN dim_customer dc ON dc.customer_key = nc.customer_key
ORDER  BY nc.customer_key, ae.exception_source;
