#  Auto Parts Management System

> A production-style data pipeline and analytics dashboard built with **Python** and **SQLite** — designed to demonstrate real-world backend, SQL, and data engineering skills.



---

##  Project Overview

This system manages the full lifecycle of an auto parts business — from inventory and suppliers to customer orders and analytics. It runs a complete **ETL pipeline** that rebuilds the database from SQL scripts, executes analytical queries, and generates a live HTML dashboard — all from a single Python entry point.

```
python pipeline.py
```

---

##  Project Structure

```
autoparts/
├── 01_schema.sql        # DDL — table definitions, constraints, foreign keys
├── 02_seed_data.sql     # DML — realistic seed data (25 parts, 12 customers, 40 orders)
├── 03_queries.sql       # 15 analytical SQL queries across 3 complexity tiers
├── pipeline.py          # Python ETL pipeline + terminal reports + HTML report builder
├── dashboard.html       # Live analytics dashboard (data injected at runtime)
└── autoparts.db         # SQLite database (auto-generated, do not commit)
```

---

##  Python Skills Demonstrated

### Object-Oriented Design
Clean dataclasses with computed properties and business logic encapsulated at the model level.

```python
@dataclass
class CustomerProfile:
    name: str
    customer_type: str
    lifetime_value: float
    tier: str = field(init=False)

    def __post_init__(self):
        self.tier = self._assign_tier()

    def _assign_tier(self) -> str:
        if self.lifetime_value >= 100_000: return "Platinum"
        if self.lifetime_value >= 50_000:  return "Gold"
        if self.lifetime_value >= 20_000:  return "Silver"
        return "Bronze"
```

### Context Manager (Resource Safety)
Database connections managed with a custom context manager — guarantees rollback on failure and clean closure every time.

```python
class DatabaseConnection:
    def __enter__(self) -> sqlite3.Connection:
        self._conn = sqlite3.connect(self.db_path)
        self._conn.row_factory = sqlite3.Row
        return self._conn

    def __exit__(self, exc_type, exc_val, exc_tb):
        if exc_type:
            self._conn.rollback()
        else:
            self._conn.commit()
        self._conn.close()
```

### Decorator Pattern
A reusable `@timeit` decorator wraps every pipeline function to log execution time — zero modification to the functions themselves.

```python
def timeit(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        start = time.perf_counter()
        result = fn(*args, **kwargs)
        log.info(f"{fn.__name__}() completed in {time.perf_counter() - start:.3f}s")
        return result
    return wrapper

@timeit
def stock_health_report(conn) -> list[StockAlert]:
    ...
```

### Generator for Memory-Efficient Streaming
Large order line datasets are streamed lazily — one row at a time — instead of loading everything into memory.

```python
def stream_order_lines(conn):
    cursor = conn.execute("SELECT ... FROM orders JOIN ...")
    while (row := cursor.fetchone()):   # walrus operator
        yield dict(row)
```

### Dynamic HTML Report Generation
The pipeline injects live query results as a JSON payload directly into the static HTML dashboard at runtime.

```python
payload = {
    "stock":     [{"s": a.status, "pn": a.part_number, ...} for a in stock],
    "monthly":   [{"m": s.month, "rev": s.revenue, ...} for s in insights],
    "customers": [{"name": c.name, "tier": c.tier, ...} for c in customers],
}
html = html.replace("/* __PIPELINE_DATA__ */", f"const LIVE = {json.dumps(payload)};")
```

**Other Python concepts used:** `logging`, `pathlib.Path`, `dataclasses`, `typing`, list comprehensions, `COALESCE`/`NULLIF` via Python fallbacks, `sorted()` with lambda key, `setdefault()` for grouping.

---

## SQL Skills Demonstrated

All queries are in [`03_queries.sql`](03_queries.sql). They are grouped into three tiers of complexity.

### Tier 1 — JOINs

**INNER JOIN** — Full parts catalogue with supplier and category detail
```sql
SELECT p.part_number, p.name, c.name AS category,
       s.name AS supplier, s.country, p.unit_price, p.stock_qty
FROM parts p
INNER JOIN categories c ON p.category_id = c.category_id
INNER JOIN suppliers  s ON p.supplier_id = s.supplier_id
ORDER BY c.name, p.unit_price DESC;
```

**LEFT JOIN** — All parts including those with zero orders (NULL-safe aggregation)
```sql
SELECT p.part_number, p.name,
       COUNT(oi.item_id)              AS times_ordered,
       COALESCE(SUM(oi.quantity), 0)  AS total_qty_sold
FROM parts p
LEFT JOIN order_items oi ON p.part_id = oi.part_id
GROUP BY p.part_id
ORDER BY total_qty_sold DESC;
```

**Self JOIN** — Parts sharing the same supplier AND warehouse (supply chain pairing)
```sql
SELECT a.part_number AS part_a, b.part_number AS part_b,
       s.name AS shared_supplier, w.name AS shared_warehouse
FROM parts a
JOIN parts      b ON a.supplier_id  = b.supplier_id
                 AND a.warehouse_id = b.warehouse_id
                 AND a.part_id < b.part_id   -- eliminates duplicate pairs
JOIN suppliers  s ON a.supplier_id  = s.supplier_id
JOIN warehouses w ON a.warehouse_id = w.warehouse_id;
```

---

### Tier 2 — Window Functions

**RANK() OVER PARTITION** — Top-selling part per category ranked by revenue
```sql
SELECT cat.name AS category, p.part_number, p.name,
       SUM(oi.quantity * oi.unit_price) AS total_revenue,
       RANK() OVER (
           PARTITION BY cat.category_id
           ORDER BY SUM(oi.quantity * oi.unit_price) DESC
       ) AS rank_in_category
FROM order_items oi
JOIN parts      p   ON oi.part_id    = p.part_id
JOIN categories cat ON p.category_id = cat.category_id
GROUP BY cat.category_id, p.part_id;
```

**LAG / LEAD** — Month-over-month revenue comparison with % change
```sql
WITH monthly AS (
    SELECT strftime('%Y-%m', o.order_date) AS month,
           SUM(oi.quantity * oi.unit_price) AS revenue
    FROM orders o JOIN order_items oi ON o.order_id = oi.order_id
    GROUP BY month
)
SELECT month,
       ROUND(revenue, 2) AS revenue,
       ROUND(LAG(revenue) OVER (ORDER BY month), 2)  AS prev_month,
       ROUND(revenue - LAG(revenue) OVER (ORDER BY month), 2) AS mom_change,
       ROUND(100.0 * (revenue - LAG(revenue) OVER (ORDER BY month))
             / NULLIF(LAG(revenue) OVER (ORDER BY month), 0), 1) AS mom_pct
FROM monthly;
```

**SUM OVER + NTILE** — Running totals and customer spend quartile segmentation
```sql
SELECT cu.name, cu.customer_type,
       ROUND(SUM(oi.quantity * oi.unit_price), 2) AS total_spend,
       NTILE(4) OVER (ORDER BY SUM(oi.quantity * oi.unit_price)) AS quartile,
       CASE NTILE(4) OVER (ORDER BY SUM(oi.quantity * oi.unit_price))
           WHEN 4 THEN 'Platinum' WHEN 3 THEN 'Gold'
           WHEN 2 THEN 'Silver'   ELSE 'Bronze'
       END AS tier
FROM customers cu
JOIN orders      o  ON cu.customer_id = o.customer_id
JOIN order_items oi ON o.order_id     = oi.order_id
GROUP BY cu.customer_id;
```

---

### Tier 3 — CTEs & Complex Queries

**Multi-CTE chain** — Supplier performance scorecard joining inventory value with sales revenue
```sql
WITH supplier_parts AS (
    SELECT s.supplier_id, s.name AS supplier, s.rating,
           COUNT(p.part_id)                   AS total_parts,
           SUM(p.stock_qty * p.unit_price)    AS inventory_value
    FROM suppliers s JOIN parts p ON s.supplier_id = p.supplier_id
    GROUP BY s.supplier_id
),
supplier_sales AS (
    SELECT p.supplier_id,
           COUNT(DISTINCT oi.order_id)        AS orders_fulfilled,
           SUM(oi.quantity * oi.unit_price)   AS revenue_generated
    FROM order_items oi JOIN parts p ON oi.part_id = p.part_id
    GROUP BY p.supplier_id
)
SELECT sp.supplier, sp.rating, sp.total_parts,
       ROUND(sp.inventory_value, 2)                    AS inventory_value,
       COALESCE(ss.orders_fulfilled, 0)                AS orders_fulfilled,
       ROUND(COALESCE(ss.revenue_generated, 0), 2)     AS revenue_generated,
       ROUND(COALESCE(ss.revenue_generated, 0)
             / NULLIF(sp.total_parts, 0), 2)           AS revenue_per_part
FROM supplier_parts sp
LEFT JOIN supplier_sales ss ON sp.supplier_id = ss.supplier_id
ORDER BY revenue_generated DESC;
```

**Correlated subquery** — Parts priced above their own category average
```sql
SELECT p.part_number, p.name, c.name AS category, p.unit_price,
       ROUND((SELECT AVG(p2.unit_price) FROM parts p2
              WHERE p2.category_id = p.category_id), 2) AS category_avg,
       ROUND(p.unit_price - (SELECT AVG(p2.unit_price) FROM parts p2
              WHERE p2.category_id = p.category_id), 2) AS price_above_avg
FROM parts p JOIN categories c ON p.category_id = c.category_id
WHERE p.unit_price > (
    SELECT AVG(p3.unit_price) FROM parts p3
    WHERE p3.category_id = p.category_id
)
ORDER BY price_above_avg DESC;
```

**EXISTS double-filter** — Customers who ordered from BOTH Brakes AND Engine categories
```sql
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
);
```

---

## 📊 Dataset at a Glance

| Entity | Count | Details |
|---|---|---|
| Parts | 25 | 8 categories, 5 warehouses |
| Suppliers | 8 | India, Germany, Japan, France |
| Customers | 12 | Retail, Workshop, Fleet types |
| Orders | 40 | Jan 2023 – Sep 2024 |
| Order line items | 120 | Realistic quantity + price data |

---

## 🛠️ Tech Stack

| Tool | Usage |
|---|---|
| Python 3.11+ | ETL pipeline, dataclasses, decorators, generators |
| SQLite 3 | Relational database (zero-config, file-based) |
| Standard library only | `sqlite3`, `json`, `pathlib`, `logging`, `dataclasses`, `functools` |

No external dependencies. Runs anywhere Python is installed.

---

##  How to Run

```bash


python pipeline.py
```

The script will:
1. Drop and recreate the SQLite database from the SQL scripts
2. Run all analytics functions and print reports to the terminal
3. Inject live data into `dashboard.html` and open it in your browser as `report.html`

---

