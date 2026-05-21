# OmniRetail — Data Quality Report

**Pipeline:** customer-360 & order reconciliation
**Database:** `curated.sqlite`

## Curated Table Overview

| Table | Rows |
|-------|-----:|
| dim_customer | 19 |
| dim_product | 12 |
| fact_order | 30 |
| fact_payment | 30 |
| fact_customer_issue | 10 |
| dq_log | 15 |

**Total DQ issues logged: 15**


---

## 1. Data Quality Issue Summary

### By Table

| table_name          | total_issues |
| ------------------- | ------------ |
| fact_order          | 7            |
| dim_customer        | 4            |
| fact_payment        | 2            |
| fact_customer_issue | 2            |

### By Rule

| rule_id | occurrences | example_description                                                                         |
| ------- | ----------- | ------------------------------------------------------------------------------------------- |
| DQ001   | 1           | Duplicate customer_id — row discarded (email: mason.d@example.com)                          |
| DQ002   | 1           | Missing email address                                                                       |
| DQ004   | 1           | Duplicate order_id — row discarded                                                          |
| DQ005   | 1           | customer_id 'C999' not found in dim_customer                                                |
| DQ006   | 2           | product_id 'P011' is inactive (active_flag = N)                                             |
| DQ007   | 1           | Completed order has suspicious quantity: -1                                                 |
| DQ008   | 1           | order_total 50.00 != qty(4) × unit_price(11.00) = 44.00                                     |
| DQ009   | 1           | order_id 'O9999' not found in fact_order                                                    |
| DQ010   | 2           | Amount mismatch on O1021: payment 44.00 vs order_total 50.00                                |
| DQ011   | 1           | Unparseable created_ts: 'bad_timestamp'                                                     |
| DQ012   | 1           | customer_id 'C999' not found in dim_customer                                                |
| DQ013   | 2           | Suspected duplicate — same name (Ava Patel) and phone (312-555-0101) as another customer_id |


---

## 2. Flagged Orders (fact_order)

**5 order(s)** contain at least one data quality flag.

| order_key | customer_key | product_key | order_date | order_status | gross_order_amount | flags_set              |
| --------- | ------------ | ----------- | ---------- | ------------ | ------------------ | ---------------------- |
| O1015     | C015         | P011        | 2025-04-11 | completed    | 19.99              | inactive_product_used  |
| O1019     | C999         | P002        | 2025-04-22 | completed    | 24.99              | invalid_customer_ref   |
| O1020     | C001         | P999        | 2025-04-25 | completed    | 12.99              | invalid_product_ref    |
| O1021     | C002         | P008        | 2025-05-02 | completed    | 50.0               | dq008_mismatch         |
| O1030     | C018         | P010        | 2025-05-26 | completed    | -21.0              | suspicious_quantity    |


---

## 3. Flagged Payments (fact_payment)

**2 payment(s)** contain at least one data quality flag.

| payment_key | order_key | payment_date | payment_method | payment_status | payment_amount | flags_set       |
| ----------- | --------- | ------------ | -------------- | -------------- | -------------- | --------------- |
| PMT021      | O1021     | 2025-05-02   | paypal         | settled        | 44.0           | amount_mismatch |
| PMT029      | O9999     | 2025-05-25   | card           | settled        | 100.0          | orphan_payment  |

### Amount Mismatch Detail

| payment_key | order_key | payment_amount | gross_order_amount | shortfall |
| ----------- | --------- | -------------- | ------------------ | --------- |
| PMT021      | O1021     | 44.0           | 50.0               | 6.0       |

### Completed Orders With No Payment

| order_key | customer_key | order_date | gross_order_amount | description                                         |
| --------- | ------------ | ---------- | ------------------ | --------------------------------------------------- |
| O1024     | C009         | 2025-05-08 | 42.0               | Completed order has no corresponding payment record |


---

## 4. Flagged Support Tickets (fact_customer_issue)

**2 ticket(s)** contain at least one data quality flag.

| ticket_id | customer_key | created_date | channel | issue_category | flags_set            | description                                    |
| --------- | ------------ | ------------ | ------- | -------------- | -------------------- | ---------------------------------------------- |
| T005      | C999         | 2025-04-24   | chat    | account        | invalid_customer_ref | Unable to find account linked to order.        |
| T010      | C017         | —            | email   | delivery       | invalid_timestamp    | Timestamp field is malformed in source system. |


---

## 5. Suspected Duplicate Customers (dim_customer)

**2 customer(s)** share the same full name and phone number under different customer IDs. Both records are retained; manual review is recommended before merging.

| customer_key | full_name | email                           | phone        | standard_state | loyalty_tier | signup_date |
| ------------ | --------- | ------------------------------- | ------------ | -------------- | ------------ | ----------- |
| C001         | Ava Patel | ava.patel@example.com           | 312-555-0101 | IL             | Gold         | 2025-01-04  |
| C019         | Ava Patel | ava.patel.duplicate@example.com | 312-555-0101 | IL             | Gold         | 2025-06-20  |
