-- ============================================================
--  AUTO PARTS MANAGEMENT SYSTEM — Schema
-- ============================================================

DROP TABLE IF EXISTS order_items;
DROP TABLE IF EXISTS orders;
DROP TABLE IF EXISTS parts;
DROP TABLE IF EXISTS suppliers;
DROP TABLE IF EXISTS customers;
DROP TABLE IF EXISTS categories;
DROP TABLE IF EXISTS warehouses;

CREATE TABLE categories (
    category_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT NOT NULL,
    description   TEXT
);

CREATE TABLE warehouses (
    warehouse_id  INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT NOT NULL,
    location      TEXT NOT NULL,
    capacity      INTEGER NOT NULL
);

CREATE TABLE suppliers (
    supplier_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT NOT NULL,
    country       TEXT NOT NULL,
    rating        REAL CHECK(rating BETWEEN 1 AND 5),
    contact_email TEXT
);

CREATE TABLE parts (
    part_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    part_number   TEXT UNIQUE NOT NULL,
    name          TEXT NOT NULL,
    category_id   INTEGER REFERENCES categories(category_id),
    supplier_id   INTEGER REFERENCES suppliers(supplier_id),
    warehouse_id  INTEGER REFERENCES warehouses(warehouse_id),
    unit_price    REAL NOT NULL,
    stock_qty     INTEGER NOT NULL DEFAULT 0,
    reorder_level INTEGER NOT NULL DEFAULT 10,
    compatible_models TEXT   -- comma-separated car models
);

CREATE TABLE customers (
    customer_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT NOT NULL,
    city          TEXT NOT NULL,
    customer_type TEXT CHECK(customer_type IN ('Retail','Workshop','Fleet')) NOT NULL,
    joined_date   TEXT NOT NULL   -- ISO date
);

CREATE TABLE orders (
    order_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id   INTEGER REFERENCES customers(customer_id),
    order_date    TEXT NOT NULL,
    status        TEXT CHECK(status IN ('Pending','Shipped','Delivered','Cancelled')) NOT NULL,
    delivery_city TEXT NOT NULL
);

CREATE TABLE order_items (
    item_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id      INTEGER REFERENCES orders(order_id),
    part_id       INTEGER REFERENCES parts(part_id),
    quantity      INTEGER NOT NULL,
    unit_price    REAL NOT NULL   -- price at time of order
);
