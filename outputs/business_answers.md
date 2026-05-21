# OmniRetail — Business Analytics


---

### Q1 — Completed Revenue by Month

_Only orders with `order_status = completed` and a matching `settled` payment._

| order_month | completed_orders | settled_revenue |
| ----------- | ---------------- | --------------- |
| 2025-03     | 9                | 440.7           |
| 2025-04     | 9                | 394.95          |
| 2025-05     | 9                | 383.2           |

**Total settled revenue across all months: $1,218.85**


---

### Q2 — Top 10 Customers by Completed Order Value

| customer_key | full_name         | completed_orders | total_spend | loyalty_tier |
| ------------ | ----------------- | ---------------- | ----------- | ------------ |
| C010         | Lucas Taylor      | 2                | 194.98      | Gold         |
| C012         | James Thomas      | 2                | 133.98      | Bronze       |
| C016         | Henry Martin      | 2                | 133.98      | Silver       |
| C007         | Sophia Miller     | 2                | 99.98       | Gold         |
| C002         | Liam Nguyen       | 2                | 89.99       | Silver       |
| C009         | Isabella Moore    | 2                | 83.25       | Bronze       |
| C004         | Emma Brown        | 1                | 74.97       | Gold         |
| C003         | Noah Williams     | 2                | 73.75       | Bronze       |
| C013         | Charlotte Jackson | 1                | 59.0        | Silver       |
| C018         | Daniel Clark      | 2                | 54.0        | Gold         |


---

### Q3 — Orders With Exceptions

**6 order(s)** have at least one exception.

| order_key | customer_key | product_key | order_date | order_status | gross_order_amount | exception_reason      |
| --------- | ------------ | ----------- | ---------- | ------------ | ------------------ | --------------------- |
| O1015     | C015         | P011        | 2025-04-11 | completed    | 19.99              | inactive_product_used |
| O1019     | C999         | P002        | 2025-04-22 | completed    | 24.99              | invalid_customer_ref  |
| O1020     | C001         | P999        | 2025-04-25 | completed    | 12.99              | invalid_product_ref   |
| O1021     | C002         | P008        | 2025-05-02 | completed    | 50.0               | amount_mismatch       |
| O1024     | C009         | P006        | 2025-05-08 | completed    | 42.0               | no_payment            |
| O1030     | C018         | P010        | 2025-05-26 | completed    | -21.0              | suspicious_quantity   |


---

### Q4 — Completed Revenue by Shipping State

| shipping_state | completed_orders | total_revenue |
| -------------- | ---------------- | ------------- |
| IL             | 8                | 315.95        |
| MA             | 4                | 278.23        |
| WA             | 3                | 192.98        |
| CA             | 4                | 169.72        |
| TX             | 3                | 141.98        |
| NY             | 3                | 96.0          |
| FL             | 3                | 65.99         |


---

### Q5 — Negative Support Tickets vs Order / Payment Exceptions

_Customers who filed at least one negative-sentiment ticket and also appear in a flagged order or payment._

**4 overlap record(s)** found — 3 customer(s) with negative tickets had no flagged exceptions.

| customer_key | full_name    | exception_source | exception_ref | exception_detail     | negative_tickets |
| ------------ | ------------ | ---------------- | ------------- | -------------------- | ---------------- |
| C001         | Ava Patel    | flagged_order    | O1020         | invalid_product_ref  | 1                |
| C002         | Liam Nguyen  | flagged_payment  | PMT021        | amount_mismatch      | 1                |
| C018         | Daniel Clark | flagged_order    | O1030         | suspicious_quantity  | 1                |
| C999         | —            | flagged_order    | O1019         | invalid_customer_ref | 1                |

> **Observation:** Customers appearing here have both a complaint on record and a data or payment exception. These are the highest-priority records for the reconciliation team to investigate.
