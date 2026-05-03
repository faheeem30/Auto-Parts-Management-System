-- ============================================================
--  AUTO PARTS MANAGEMENT SYSTEM — SQL Queries
--  Covers: JOINs · Window Functions · Complex Queries (CTEs, Subqueries)
-- ============================================================


-- ─────────────────────────────────────────────────────────────
-- SECTION 1: JOINs
-- ─────────────────────────────────────────────────────────────

-- Q1. INNER JOIN — Full part catalogue with supplier and category
SELECT
    p.part_number,
    p.name            AS part_name,
    c.name            AS category,
    s.name            AS supplier,
    s.country         AS supplier_country,
    p.unit_price,
    p.stock_qty
FROM parts p
INNER JOIN categories  c ON p.category_id = c.category_id
INNER JOIN suppliers   s ON p.supplier_id = s.supplier_id
ORDER BY c.name, p.unit_price DESC;


-- Q2. LEFT JOIN — All parts including those with zero orders
SELECT
    p.part_number,
    p.name            AS part_name,
    COUNT(oi.item_id) AS times_ordered,
    COALESCE(SUM(oi.quantity), 0) AS total_qty_sold
FROM parts p
LEFT JOIN order_items oi ON p.part_id = oi.part_id
GROUP BY p.part_id, p.part_number, p.name
ORDER BY total_qty_sold DESC;


-- Q3. Multi-table JOIN — Complete order receipt
SELECT
    o.order_id,
    o.order_date,
    cu.name           AS customer,
    cu.customer_type,
    cu.city           AS customer_city,
    p.part_number,
    p.name            AS part_name,
    cat.name          AS category,
    oi.quantity,
    oi.unit_price,
    (oi.quantity * oi.unit_price) AS line_total
FROM orders o
JOIN customers   cu  ON o.customer_id  = cu.customer_id
JOIN order_items oi  ON o.order_id     = oi.order_id
JOIN parts       p   ON oi.part_id     = p.part_id
JOIN categories  cat ON p.category_id  = cat.category_id
ORDER BY o.order_date, o.order_id;


-- Q4. Self-like JOIN — Parts from same supplier & warehouse (supply chain pairing)
SELECT
    a.part_number   AS part_a,
    a.name          AS name_a,
    b.part_number   AS part_b,
    b.name          AS name_b,
    s.name          AS shared_supplier,
    w.name          AS shared_warehouse
FROM parts a
JOIN parts       b ON a.supplier_id = b.supplier_id
                   AND a.warehouse_id = b.warehouse_id
                   AND a.part_id < b.part_id   -- avoid duplicates
JOIN suppliers   s ON a.supplier_id = s.supplier_id
JOIN warehouses  w ON a.warehouse_id = w.warehouse_id
ORDER BY shared_supplier;


-- ─────────────────────────────────────────────────────────────
-- SECTION 2: WINDOW FUNCTIONS
-- ─────────────────────────────────────────────────────────────

-- Q5. RANK — Top-selling parts by category (revenue)
SELECT
    cat.name          AS category,
    p.part_number,
    p.name            AS part_name,
    SUM(oi.quantity * oi.unit_price) AS total_revenue,
    RANK() OVER (
        PARTITION BY cat.category_id
        ORDER BY SUM(oi.quantity * oi.unit_price) DESC
    ) AS rank_in_category
FROM order_items oi
JOIN parts      p   ON oi.part_id    = p.part_id
JOIN categories cat ON p.category_id = cat.category_id
GROUP BY cat.category_id, p.part_id
ORDER BY cat.name, rank_in_category;


-- Q6. ROW_NUMBER + DENSE_RANK — Customer purchase leaderboard
SELECT
    cu.name           AS customer,
    cu.customer_type,
    COUNT(DISTINCT o.order_id)           AS total_orders,
    SUM(oi.quantity * oi.unit_price)     AS lifetime_value,
    ROW_NUMBER()  OVER (ORDER BY SUM(oi.quantity * oi.unit_price) DESC) AS row_num,
    DENSE_RANK()  OVER (ORDER BY SUM(oi.quantity * oi.unit_price) DESC) AS dense_rank_lv,
    DENSE_RANK()  OVER (
        PARTITION BY cu.customer_type
        ORDER BY SUM(oi.quantity * oi.unit_price) DESC
    ) AS rank_in_type
FROM customers   cu
JOIN orders      o  ON cu.customer_id = o.customer_id
JOIN order_items oi ON o.order_id     = oi.order_id
GROUP BY cu.customer_id
ORDER BY lifetime_value DESC;


-- Q7. LAG / LEAD — Month-over-month revenue comparison
WITH monthly AS (
    SELECT
        strftime('%Y-%m', o.order_date)       AS month,
        SUM(oi.quantity * oi.unit_price)       AS revenue
    FROM orders o
    JOIN order_items oi ON o.order_id = oi.order_id
    GROUP BY month
)
SELECT
    month,
    ROUND(revenue, 2)                          AS revenue,
    ROUND(LAG(revenue)  OVER (ORDER BY month), 2) AS prev_month_revenue,
    ROUND(LEAD(revenue) OVER (ORDER BY month), 2) AS next_month_revenue,
    ROUND(revenue - LAG(revenue) OVER (ORDER BY month), 2) AS mom_change,
    ROUND(
        100.0 * (revenue - LAG(revenue) OVER (ORDER BY month))
              / NULLIF(LAG(revenue) OVER (ORDER BY month), 0),
    1) AS mom_pct_change
FROM monthly
ORDER BY month;


-- Q8. SUM OVER — Running total & cumulative share
SELECT
    strftime('%Y-%m', o.order_date) AS month,
    SUM(oi.quantity * oi.unit_price) AS monthly_revenue,
    SUM(SUM(oi.quantity * oi.unit_price))
        OVER (ORDER BY strftime('%Y-%m', o.order_date)
              ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
        ) AS running_total,
    ROUND(
        100.0 * SUM(oi.quantity * oi.unit_price)
              / SUM(SUM(oi.quantity * oi.unit_price)) OVER (),
    2) AS pct_of_total
FROM orders o
JOIN order_items oi ON o.order_id = oi.order_id
GROUP BY month
ORDER BY month;


-- Q9. NTILE — Segment customers into spend quartiles
SELECT
    cu.name,
    cu.customer_type,
    ROUND(SUM(oi.quantity * oi.unit_price), 2) AS total_spend,
    NTILE(4) OVER (ORDER BY SUM(oi.quantity * oi.unit_price)) AS spend_quartile,
    CASE NTILE(4) OVER (ORDER BY SUM(oi.quantity * oi.unit_price))
        WHEN 1 THEN 'Bronze'
        WHEN 2 THEN 'Silver'
        WHEN 3 THEN 'Gold'
        WHEN 4 THEN 'Platinum'
    END AS tier
FROM customers   cu
JOIN orders      o  ON cu.customer_id = o.customer_id
JOIN order_items oi ON o.order_id     = oi.order_id
GROUP BY cu.customer_id
ORDER BY total_spend DESC;


-- Q10. AVG OVER (rolling 3-month) — Moving average revenue
WITH monthly AS (
    SELECT
        strftime('%Y-%m', o.order_date)       AS month,
        SUM(oi.quantity * oi.unit_price)       AS revenue
    FROM orders o
    JOIN order_items oi ON o.order_id = oi.order_id
    GROUP BY month
)
SELECT
    month,
    ROUND(revenue, 2) AS monthly_revenue,
    ROUND(
        AVG(revenue) OVER (
            ORDER BY month
            ROWS BETWEEN 2 PRECEDING AND CURRENT ROW
        ), 2
    ) AS rolling_3m_avg
FROM monthly
ORDER BY month;


-- ─────────────────────────────────────────────────────────────
-- SECTION 3: COMPLEX QUERIES — CTEs · Subqueries · CASE
-- ─────────────────────────────────────────────────────────────

-- Q11. CTE — Stock health dashboard (flag low-stock, overstocked)
WITH stock_status AS (
    SELECT
        p.part_id,
        p.part_number,
        p.name,
        c.name          AS category,
        w.name          AS warehouse,
        p.stock_qty,
        p.reorder_level,
        p.unit_price,
        CASE
            WHEN p.stock_qty = 0                THEN 'OUT OF STOCK'
            WHEN p.stock_qty <= p.reorder_level THEN 'CRITICAL'
            WHEN p.stock_qty <= p.reorder_level * 2 THEN 'LOW'
            WHEN p.stock_qty > p.reorder_level * 10 THEN 'OVERSTOCK'
            ELSE 'HEALTHY'
        END AS stock_health,
        (p.stock_qty * p.unit_price) AS inventory_value
    FROM parts p
    JOIN categories c ON p.category_id = c.category_id
    JOIN warehouses w ON p.warehouse_id = w.warehouse_id
)
SELECT
    stock_health,
    COUNT(*)                    AS part_count,
    ROUND(SUM(inventory_value), 2) AS total_value,
    GROUP_CONCAT(part_number, ', ') AS parts
FROM stock_status
GROUP BY stock_health
ORDER BY CASE stock_health
    WHEN 'OUT OF STOCK' THEN 1
    WHEN 'CRITICAL'     THEN 2
    WHEN 'LOW'          THEN 3
    WHEN 'HEALTHY'      THEN 4
    WHEN 'OVERSTOCK'    THEN 5
END;


-- Q12. Correlated Subquery — Parts priced above their category average
SELECT
    p.part_number,
    p.name             AS part_name,
    c.name             AS category,
    p.unit_price,
    ROUND((
        SELECT AVG(p2.unit_price)
        FROM parts p2
        WHERE p2.category_id = p.category_id
    ), 2)              AS category_avg_price,
    ROUND(p.unit_price - (
        SELECT AVG(p2.unit_price)
        FROM parts p2
        WHERE p2.category_id = p.category_id
    ), 2)              AS price_above_avg
FROM parts p
JOIN categories c ON p.category_id = c.category_id
WHERE p.unit_price > (
    SELECT AVG(p3.unit_price)
    FROM parts p3
    WHERE p3.category_id = p.category_id
)
ORDER BY price_above_avg DESC;


-- Q13. Multi-CTE chain — Supplier performance scorecard
WITH supplier_parts AS (
    SELECT
        s.supplier_id,
        s.name          AS supplier,
        s.rating,
        COUNT(p.part_id) AS total_parts,
        SUM(p.stock_qty * p.unit_price) AS inventory_value
    FROM suppliers s
    JOIN parts p ON s.supplier_id = p.supplier_id
    GROUP BY s.supplier_id
),
supplier_sales AS (
    SELECT
        p.supplier_id,
        COUNT(DISTINCT oi.order_id)           AS orders_fulfilled,
        SUM(oi.quantity * oi.unit_price)      AS revenue_generated
    FROM order_items oi
    JOIN parts p ON oi.part_id = p.part_id
    GROUP BY p.supplier_id
)
SELECT
    sp.supplier,
    sp.rating,
    sp.total_parts,
    ROUND(sp.inventory_value, 2)      AS inventory_value,
    COALESCE(ss.orders_fulfilled, 0)  AS orders_fulfilled,
    ROUND(COALESCE(ss.revenue_generated, 0), 2) AS revenue_generated,
    ROUND(COALESCE(ss.revenue_generated, 0) / NULLIF(sp.total_parts, 0), 2) AS revenue_per_part
FROM supplier_parts  sp
LEFT JOIN supplier_sales ss ON sp.supplier_id = ss.supplier_id
ORDER BY revenue_generated DESC;


-- Q14. EXISTS subquery — Customers who ordered Brakes AND Engine parts
SELECT cu.name, cu.customer_type, cu.city
FROM customers cu
WHERE EXISTS (
    SELECT 1 FROM orders o
    JOIN order_items oi ON o.order_id = oi.order_id
    JOIN parts p ON oi.part_id = p.part_id
    JOIN categories c ON p.category_id = c.category_id
    WHERE o.customer_id = cu.customer_id AND c.name = 'Brakes'
)
AND EXISTS (
    SELECT 1 FROM orders o
    JOIN order_items oi ON o.order_id = oi.order_id
    JOIN parts p ON oi.part_id = p.part_id
    JOIN categories c ON p.category_id = c.category_id
    WHERE o.customer_id = cu.customer_id AND c.name = 'Engine'
)
ORDER BY cu.name;


-- Q15. Recursive-style CTE — Reorder chain: what to buy from which supplier
WITH low_stock AS (
    SELECT
        p.part_id,
        p.part_number,
        p.name           AS part_name,
        p.stock_qty,
        p.reorder_level,
        (p.reorder_level * 3 - p.stock_qty) AS suggested_order_qty,
        p.unit_price,
        s.name           AS supplier,
        s.contact_email,
        w.name           AS warehouse
    FROM parts p
    JOIN suppliers  s ON p.supplier_id  = s.supplier_id
    JOIN warehouses w ON p.warehouse_id = w.warehouse_id
    WHERE p.stock_qty <= p.reorder_level
),
purchase_orders AS (
    SELECT
        supplier,
        contact_email,
        warehouse,
        COUNT(*)                              AS parts_to_reorder,
        SUM(suggested_order_qty * unit_price) AS estimated_po_value,
        GROUP_CONCAT(part_number || '×' || suggested_order_qty, ' | ') AS order_detail
    FROM low_stock
    GROUP BY supplier, contact_email, warehouse
)
SELECT * FROM purchase_orders
ORDER BY estimated_po_value DESC;
