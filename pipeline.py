"""
============================================================
 AUTO PARTS MANAGEMENT SYSTEM — Python Pipeline + UI
 Runs the full analytics pipeline, then opens a live
 HTML dashboard in your browser.
============================================================
"""

import sqlite3
import time
import logging
import functools
import json
import webbrowser
from pathlib import Path
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

# ── Setup ────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S"
)
log = logging.getLogger("autoparts")

BASE_DIR = Path(__file__).parent
DB_PATH  = BASE_DIR / "autoparts.db"
SQL_DIR  = BASE_DIR
UI_SRC   = BASE_DIR / "dashboard.html"   # static dashboard shipped alongside
UI_OUT   = BASE_DIR / "report.html"      # generated report with live data injected


# ── Decorator: execution timer ────────────────────────────────
def timeit(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        start = time.perf_counter()
        result = fn(*args, **kwargs)
        elapsed = time.perf_counter() - start
        log.info(f"{fn.__name__}() completed in {elapsed:.3f}s")
        return result
    return wrapper


# ── Database context manager ──────────────────────────────────
class DatabaseConnection:
    def __init__(self, db_path: Path):
        self.db_path = db_path
        self._conn: Optional[sqlite3.Connection] = None

    def __enter__(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.db_path)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        log.info(f"Connected to {self.db_path.name}")
        return self._conn

    def __exit__(self, exc_type, exc_val, exc_tb):
        if exc_type:
            self._conn.rollback()
            log.error(f"Transaction rolled back: {exc_val}")
        else:
            self._conn.commit()
        self._conn.close()
        log.info("Connection closed")
        return False


# ── Dataclasses ───────────────────────────────────────────────
@dataclass
class StockAlert:
    part_number: str
    part_name: str
    category: str
    warehouse: str
    stock_qty: int
    reorder_level: int
    status: str
    unit_price: float

    @property
    def inventory_value(self) -> float:
        return self.stock_qty * self.unit_price

    @property
    def suggested_order(self) -> int:
        return max(0, self.reorder_level * 3 - self.stock_qty)


@dataclass
class SalesInsight:
    month: str
    revenue: float
    prev_revenue: float = 0.0
    running_total: float = 0.0

    @property
    def mom_change_pct(self) -> float:
        if self.prev_revenue == 0:
            return 0.0
        return round(100 * (self.revenue - self.prev_revenue) / self.prev_revenue, 1)

    @property
    def trend_arrow(self) -> str:
        if self.mom_change_pct > 5:  return "▲"
        if self.mom_change_pct < -5: return "▼"
        return "→"


@dataclass
class CustomerProfile:
    name: str
    customer_type: str
    city: str
    total_orders: int
    lifetime_value: float
    tier: str = field(init=False)

    def __post_init__(self):
        self.tier = self._assign_tier()

    def _assign_tier(self) -> str:
        if self.lifetime_value >= 100_000: return "Platinum"
        if self.lifetime_value >= 50_000:  return "Gold"
        if self.lifetime_value >= 20_000:  return "Silver"
        return "Bronze"


# ── Database setup ────────────────────────────────────────────
@timeit
def setup_database(conn: sqlite3.Connection) -> None:
    sql_files = sorted(SQL_DIR.glob("0[12]_*.sql"))
    if not sql_files:
        raise FileNotFoundError(
            f"No SQL files found in {SQL_DIR}. "
            "Ensure 01_schema.sql and 02_seed_data.sql are in the same folder."
        )
    for sql_file in sql_files:
        log.info(f"Executing {sql_file.name}")
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.executescript(sql_file.read_text(encoding="utf-8"))
        conn.execute("PRAGMA foreign_keys = ON")


# ── Query helpers ─────────────────────────────────────────────
def fetch_all(conn, query, params=()):
    return [dict(r) for r in conn.execute(query, params).fetchall()]

def fetch_one(conn, query, params=()):
    row = conn.execute(query, params).fetchone()
    return dict(row) if row else None


# ── Generator ────────────────────────────────────────────────
def stream_order_lines(conn):
    query = """
        SELECT o.order_id, o.order_date, cu.name AS customer,
               p.part_number, p.name AS part, oi.quantity,
               oi.unit_price, (oi.quantity * oi.unit_price) AS line_total
        FROM orders o
        JOIN customers   cu ON o.customer_id = cu.customer_id
        JOIN order_items oi ON o.order_id    = oi.order_id
        JOIN parts       p  ON oi.part_id    = p.part_id
        ORDER BY o.order_date
    """
    cursor = conn.execute(query)
    while (row := cursor.fetchone()):
        yield dict(row)


# ── Analysis functions ────────────────────────────────────────
@timeit
def stock_health_report(conn) -> list[StockAlert]:
    rows = fetch_all(conn, """
        SELECT p.part_number, p.name AS part_name, c.name AS category, w.name AS warehouse,
               p.stock_qty, p.reorder_level, p.unit_price,
               CASE
                 WHEN p.stock_qty = 0                    THEN 'OUT OF STOCK'
                 WHEN p.stock_qty <= p.reorder_level     THEN 'CRITICAL'
                 WHEN p.stock_qty <= p.reorder_level * 2 THEN 'LOW'
                 WHEN p.stock_qty > p.reorder_level * 10 THEN 'OVERSTOCK'
                 ELSE 'HEALTHY'
               END AS status
        FROM parts p
        JOIN categories c ON p.category_id = c.category_id
        JOIN warehouses w ON p.warehouse_id = w.warehouse_id
        ORDER BY p.stock_qty ASC
    """)
    return [StockAlert(**r) for r in rows]


@timeit
def monthly_sales_insights(conn) -> list[SalesInsight]:
    rows = fetch_all(conn, """
        WITH m AS (
            SELECT strftime('%Y-%m', o.order_date) AS month,
                   SUM(oi.quantity * oi.unit_price) AS revenue
            FROM orders o JOIN order_items oi ON o.order_id = oi.order_id
            GROUP BY month
        )
        SELECT month, revenue,
               COALESCE(LAG(revenue) OVER (ORDER BY month), 0) AS prev_revenue,
               SUM(revenue) OVER (ORDER BY month
                   ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
               ) AS running_total
        FROM m ORDER BY month
    """)
    return [SalesInsight(**r) for r in rows]


@timeit
def customer_profiles(conn) -> list[CustomerProfile]:
    rows = fetch_all(conn, """
        SELECT cu.name, cu.customer_type, cu.city,
               COUNT(DISTINCT o.order_id) AS total_orders,
               ROUND(SUM(oi.quantity * oi.unit_price), 2) AS lifetime_value
        FROM customers cu
        JOIN orders      o  ON cu.customer_id = o.customer_id
        JOIN order_items oi ON o.order_id     = oi.order_id
        GROUP BY cu.customer_id
        ORDER BY lifetime_value DESC
    """)
    return [CustomerProfile(**r) for r in rows]


@timeit
def top_parts_by_category(conn) -> list[dict]:
    return fetch_all(conn, """
        WITH ranked AS (
            SELECT cat.name AS category, p.part_number, p.name AS part_name,
                   SUM(oi.quantity * oi.unit_price) AS revenue,
                   RANK() OVER (
                       PARTITION BY cat.category_id
                       ORDER BY SUM(oi.quantity * oi.unit_price) DESC
                   ) AS rank_in_cat
            FROM order_items oi
            JOIN parts      p   ON oi.part_id    = p.part_id
            JOIN categories cat ON p.category_id = cat.category_id
            GROUP BY cat.category_id, p.part_id
        )
        SELECT category, part_number, part_name, ROUND(revenue,2) AS revenue
        FROM ranked WHERE rank_in_cat = 1
        ORDER BY revenue DESC
    """)


@timeit
def category_revenue(conn) -> list[dict]:
    return fetch_all(conn, """
        SELECT cat.name AS category,
               ROUND(SUM(oi.quantity * oi.unit_price), 2) AS revenue
        FROM order_items oi
        JOIN parts      p   ON oi.part_id    = p.part_id
        JOIN categories cat ON p.category_id = cat.category_id
        GROUP BY cat.category_id
        ORDER BY revenue DESC
    """)


@timeit
def supplier_scorecard(conn) -> list[dict]:
    return fetch_all(conn, """
        WITH sp AS (
            SELECT s.supplier_id, s.name AS supplier, s.rating, s.country,
                   COUNT(p.part_id) AS total_parts,
                   ROUND(SUM(p.stock_qty * p.unit_price),2) AS inventory_value
            FROM suppliers s JOIN parts p ON s.supplier_id = p.supplier_id
            GROUP BY s.supplier_id
        ),
        ss AS (
            SELECT p.supplier_id,
                   COUNT(DISTINCT oi.order_id) AS orders_fulfilled,
                   ROUND(SUM(oi.quantity * oi.unit_price),2) AS revenue_generated
            FROM order_items oi JOIN parts p ON oi.part_id = p.part_id
            GROUP BY p.supplier_id
        )
        SELECT sp.supplier, sp.country, sp.rating, sp.total_parts,
               sp.inventory_value,
               COALESCE(ss.orders_fulfilled,0)   AS orders_fulfilled,
               COALESCE(ss.revenue_generated,0)  AS revenue_generated,
               ROUND(COALESCE(ss.revenue_generated,0)/NULLIF(sp.total_parts,0),2) AS revenue_per_part
        FROM sp LEFT JOIN ss ON sp.supplier_id = ss.supplier_id
        ORDER BY revenue_generated DESC
    """)


@timeit
def reorder_purchase_plan(conn) -> list[dict]:
    alerts = [a for a in stock_health_report(conn)
              if a.status in ("CRITICAL", "OUT OF STOCK", "LOW")]
    plan: dict[str, list] = {}
    for alert in alerts:
        row = fetch_one(conn, """
            SELECT s.name AS supplier, s.contact_email
            FROM parts p JOIN suppliers s ON p.supplier_id = s.supplier_id
            WHERE p.part_number = ?
        """, (alert.part_number,))
        if row:
            key = row["supplier"]
            plan.setdefault(key, []).append({
                "part_number": alert.part_number,
                "part_name":   alert.part_name,
                "qty":         alert.suggested_order,
                "unit_price":  alert.unit_price,
                "line_value":  round(alert.suggested_order * alert.unit_price, 2),
                "email":       row["contact_email"]
            })
    return [
        {
            "supplier": sup,
            "email":    items[0]["email"],
            "items":    items,
            "po_total": round(sum(i["line_value"] for i in items), 2)
        }
        for sup, items in sorted(
            plan.items(), key=lambda x: -sum(i["line_value"] for i in x[1])
        )
    ]


# ── Terminal pretty-print ─────────────────────────────────────
SEP  = "─" * 68
DSEP = "═" * 68

def header(t): print(f"\n{DSEP}\n  {t.upper()}\n{DSEP}")
def section(t): print(f"\n{SEP}\n  {t}\n{SEP}")

def print_stock_report(alerts):
    header("📦  Stock Health Report")
    icon_map = {"OUT OF STOCK":"🔴","CRITICAL":"🟠","LOW":"🟡","HEALTHY":"🟢","OVERSTOCK":"🔵"}
    by: dict[str,list] = {}
    for a in alerts: by.setdefault(a.status,[]).append(a)
    for s in ["OUT OF STOCK","CRITICAL","LOW","HEALTHY","OVERSTOCK"]:
        items = by.get(s,[])
        if not items: continue
        print(f"\n{icon_map.get(s,'⚪')} {s} ({len(items)} parts)")
        for a in items:
            print(f"   {a.part_number:<12} {a.part_name:<30} "
                  f"Stock:{a.stock_qty:>4} / Reorder:{a.reorder_level:>3}  "
                  f"₹{a.inventory_value:>10,.0f}")

def print_sales_report(insights):
    header("📊  Monthly Revenue Insights")
    print(f"\n  {'Month':<10} {'Revenue':>12} {'MoM %':>8} {'Trend':>5} {'Running Total':>15}")
    print(f"  {'─'*10} {'─'*12} {'─'*8} {'─'*5} {'─'*15}")
    for s in insights:
        print(f"  {s.month:<10} ₹{s.revenue:>11,.0f} "
              f"{s.mom_change_pct:>+7.1f}%  {s.trend_arrow:>3}  "
              f"₹{s.running_total:>14,.0f}")

def print_customer_report(profiles):
    header("👥  Customer Profiles & Tiers")
    icons = {"Platinum":"💎","Gold":"🥇","Silver":"🥈","Bronze":"🥉"}
    for p in profiles:
        print(f"  {icons.get(p.tier,'')} {p.tier:<10} {p.name:<25} "
              f"{p.customer_type:<10} {p.city:<15} "
              f"Orders:{p.total_orders:>3}  LTV:₹{p.lifetime_value:>12,.0f}")

def print_top_parts(parts):
    header("🏆  Top Revenue Part per Category")
    print(f"\n  {'Category':<15} {'Part No.':<12} {'Part Name':<35} {'Revenue':>12}")
    print(f"  {'─'*15} {'─'*12} {'─'*35} {'─'*12}")
    for p in parts:
        print(f"  {p['category']:<15} {p['part_number']:<12} "
              f"{p['part_name']:<35} ₹{p['revenue']:>11,.0f}")

def print_purchase_plan(plan):
    header("🛒  Purchase Order Plan")
    for po in plan:
        print(f"\n  Supplier : {po['supplier']}")
        print(f"  Email    : {po['email']}")
        print(f"  {'Part No.':<12} {'Name':<32} {'Qty':>5} {'Unit':>10} {'Total':>12}")
        print(f"  {'─'*12} {'─'*32} {'─'*5} {'─'*10} {'─'*12}")
        for i in po["items"]:
            print(f"  {i['part_number']:<12} {i['part_name']:<32} "
                  f"{i['qty']:>5} ₹{i['unit_price']:>9,.0f} ₹{i['line_value']:>11,.0f}")
        print(f"  {'PO TOTAL':>62} ₹{po['po_total']:>11,.0f}")

def print_order_stream_sample(conn, limit=8):
    header(f"🔄  Order Line Stream (first {limit})")
    print(f"\n  {'Order':>6} {'Date':<12} {'Customer':<22} {'Part':<10} {'Qty':>4} {'Total':>12}")
    print(f"  {'─'*6} {'─'*12} {'─'*22} {'─'*10} {'─'*4} {'─'*12}")
    for i, line in enumerate(stream_order_lines(conn)):
        if i >= limit: break
        print(f"  {line['order_id']:>6} {line['order_date']:<12} "
              f"{line['customer']:<22} {line['part_number']:<10} "
              f"{line['quantity']:>4} ₹{line['line_total']:>11,.0f}")


# ── HTML Report Builder ───────────────────────────────────────
def build_html_report(stock, insights, customers, top_parts,
                       cat_rev, suppliers, po_plan, run_at):
    """Inject live SQL data into dashboard.html → report.html, then open it."""

    payload = {
        "runAt":     run_at,
        "stock":     [{"s":a.status,"pn":a.part_number,"name":a.part_name,
                        "cat":a.category,"wh":a.warehouse,"qty":a.stock_qty,
                        "rl":a.reorder_level,"up":a.unit_price} for a in stock],
        "monthly":   [{"m":s.month,"rev":s.revenue,"prev":s.prev_revenue,
                        "rt":s.running_total} for s in insights],
        "customers": [{"name":c.name,"type":c.customer_type,"city":c.city,
                        "orders":c.total_orders,"ltv":c.lifetime_value,
                        "tier":c.tier} for c in customers],
        "topParts":  top_parts,
        "catRev":    cat_rev,
        "suppliers": suppliers,
        "poPlan":    po_plan,
    }

    json_block = f"const LIVE = {json.dumps(payload, indent=2)};"

    if UI_SRC.exists():
        html = UI_SRC.read_text(encoding="utf-8")
        # Insert live data right before closing </script>
        html = html.replace(
            "/* __PIPELINE_DATA__ */",
            json_block,
            1
        )
        # Fallback: prepend to first <script> if marker not found
        if json_block not in html:
            html = html.replace("<script>", f"<script>\n{json_block}\n", 1)
    else:
        # Minimal self-contained fallback
        rows = "".join(
            f"<tr><td>{a['s']}</td><td>{a['pn']}</td><td>{a['name']}</td>"
            f"<td>{a['qty']}</td><td>{a['rl']}</td>"
            f"<td>₹{a['qty']*a['up']:,.0f}</td></tr>"
            for a in payload["stock"]
        )
        html = f"""<!DOCTYPE html><html lang="en"><head><meta charset="UTF-8"/>
<title>AutoParts — {run_at}</title>
<style>body{{font-family:monospace;background:#0b0e13;color:#e8edf5;padding:32px}}
h1{{color:#f5a623}}table{{border-collapse:collapse;width:100%}}
th{{background:#161d2b;padding:8px;text-align:left;color:#6b7a99;font-size:11px}}
td{{padding:8px;border-bottom:1px solid #1f2d45;font-size:12px}}</style></head>
<body><h1>🚗 AutoParts — {run_at}</h1>
<p style="color:#f06292">⚠ Place <code>dashboard.html</code> next to pipeline.py for the full UI.</p>
<h2>Stock Health</h2>
<table><thead><tr><th>Status</th><th>Part No</th><th>Name</th>
<th>Stock</th><th>Reorder</th><th>Inv. Value</th></tr></thead>
<tbody>{rows}</tbody></table></body></html>"""

    UI_OUT.write_text(html, encoding="utf-8")
    log.info(f"HTML report written → {UI_OUT.name}")

    webbrowser.open(UI_OUT.as_uri())
    log.info("Dashboard opened in your default browser 🚀")


# ── Main ──────────────────────────────────────────────────────
def main():
    run_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(DSEP)
    print("  🚗  AUTO PARTS MANAGEMENT — Pipeline + UI")
    print(f"  Run at: {run_at}")
    print(DSEP)

    if DB_PATH.exists():
        DB_PATH.unlink()

    with DatabaseConnection(DB_PATH) as conn:
        setup_database(conn)

        stock     = stock_health_report(conn)
        insights  = monthly_sales_insights(conn)
        customers = customer_profiles(conn)
        top_parts = top_parts_by_category(conn)
        cat_rev   = category_revenue(conn)
        suppliers = supplier_scorecard(conn)
        po_plan   = reorder_purchase_plan(conn)

        print_stock_report(stock)
        print_sales_report(insights)
        print_customer_report(customers)
        print_top_parts(top_parts)
        print_purchase_plan(po_plan)
        print_order_stream_sample(conn)

    critical  = [a for a in stock if a.status in ("CRITICAL", "OUT OF STOCK")]
    total_inv = sum(a.inventory_value for a in stock)
    total_rev = insights[-1].running_total if insights else 0

    section("📋  Executive Summary")
    print(f"  Total inventory value  : ₹{total_inv:>14,.0f}")
    print(f"  Total pipeline revenue : ₹{total_rev:>14,.0f}")
    print(f"  Parts needing reorder  : {len(critical):>4}")
    print(f"  Active customers       : {len(customers):>4}")
    print(f"  Purchase orders raised : {len(po_plan):>4}")
    print(f"\n{DSEP}\n")

    # Build HTML dashboard and auto-open in browser
    build_html_report(
        stock, insights, customers, top_parts,
        cat_rev, suppliers, po_plan, run_at
    )


if __name__ == "__main__":
    main()
