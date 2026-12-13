-- Domain (business) data for the supply chain analytics platform.
-- Loaded by scripts/load_domain_data.py. Safe to re-run: drops and recreates the schema.

DROP SCHEMA IF EXISTS supply_chain CASCADE;
CREATE SCHEMA supply_chain;
SET search_path TO supply_chain;

CREATE TABLE suppliers (
    supplier_id      INTEGER PRIMARY KEY,
    supplier_name    TEXT NOT NULL,
    country          TEXT NOT NULL,
    city             TEXT,
    contact_email    TEXT,
    rating           NUMERIC(2,1),
    lead_time_days   INTEGER,
    payment_terms    TEXT,
    is_active        BOOLEAN NOT NULL DEFAULT TRUE,
    onboarded_date   DATE
);

CREATE TABLE products (
    product_id       INTEGER PRIMARY KEY,
    sku              TEXT UNIQUE NOT NULL,
    product_name     TEXT NOT NULL,
    category         TEXT NOT NULL,
    sub_category     TEXT NOT NULL,
    brand            TEXT,
    supplier_id      INTEGER REFERENCES suppliers(supplier_id),
    unit_cost        NUMERIC(12,2) NOT NULL,
    unit_price       NUMERIC(12,2) NOT NULL,
    weight_kg        NUMERIC(8,2),
    reorder_level    INTEGER,
    is_active        BOOLEAN NOT NULL DEFAULT TRUE,
    launched_date    DATE
);

CREATE TABLE warehouses (
    warehouse_id     INTEGER PRIMARY KEY,
    warehouse_name   TEXT NOT NULL,
    city             TEXT NOT NULL,
    state            TEXT NOT NULL,
    country          TEXT NOT NULL,
    region           TEXT NOT NULL,
    capacity_units   INTEGER,
    manager_name     TEXT,
    opened_date      DATE
);

CREATE TABLE customers (
    customer_id      INTEGER PRIMARY KEY,
    customer_name    TEXT NOT NULL,
    segment          TEXT NOT NULL,
    city             TEXT,
    state            TEXT,
    country          TEXT,
    region           TEXT,
    email            TEXT,
    credit_limit     NUMERIC(14,2),
    created_date     DATE
);

CREATE TABLE inventory (
    inventory_id       INTEGER PRIMARY KEY,
    product_id         INTEGER NOT NULL REFERENCES products(product_id),
    warehouse_id       INTEGER NOT NULL REFERENCES warehouses(warehouse_id),
    quantity_on_hand   INTEGER NOT NULL,
    quantity_reserved  INTEGER NOT NULL,
    reorder_point      INTEGER,
    safety_stock       INTEGER,
    last_restock_date  DATE,
    snapshot_date      DATE NOT NULL,
    UNIQUE (product_id, warehouse_id, snapshot_date)
);

CREATE TABLE invoices (
    invoice_id       INTEGER PRIMARY KEY,
    invoice_number   TEXT UNIQUE NOT NULL,
    customer_id      INTEGER NOT NULL REFERENCES customers(customer_id),
    warehouse_id     INTEGER NOT NULL REFERENCES warehouses(warehouse_id),
    invoice_date     DATE NOT NULL,
    due_date         DATE NOT NULL,
    status           TEXT NOT NULL,
    payment_method   TEXT,
    currency         TEXT NOT NULL DEFAULT 'USD',
    subtotal         NUMERIC(14,2) NOT NULL,
    discount_amount  NUMERIC(14,2) NOT NULL,
    tax_amount       NUMERIC(14,2) NOT NULL,
    total_amount     NUMERIC(14,2) NOT NULL,
    paid_amount      NUMERIC(14,2) NOT NULL,
    paid_date        DATE
);

CREATE TABLE invoice_lines (
    line_id          INTEGER PRIMARY KEY,
    invoice_id       INTEGER NOT NULL REFERENCES invoices(invoice_id),
    product_id       INTEGER NOT NULL REFERENCES products(product_id),
    quantity         INTEGER NOT NULL,
    unit_price       NUMERIC(12,2) NOT NULL,
    discount_pct     NUMERIC(4,2) NOT NULL,
    line_total       NUMERIC(14,2) NOT NULL
);

CREATE TABLE shipments (
    shipment_id      INTEGER PRIMARY KEY,
    invoice_id       INTEGER NOT NULL REFERENCES invoices(invoice_id),
    warehouse_id     INTEGER NOT NULL REFERENCES warehouses(warehouse_id),
    carrier          TEXT NOT NULL,
    shipping_mode    TEXT NOT NULL,
    ship_date        DATE NOT NULL,
    promised_date    DATE NOT NULL,
    delivered_date   DATE,
    status           TEXT NOT NULL,
    freight_cost     NUMERIC(12,2),
    distance_km      INTEGER
);

CREATE INDEX ix_products_supplier   ON products(supplier_id);
CREATE INDEX ix_inventory_warehouse ON inventory(warehouse_id);
CREATE INDEX ix_invoices_customer   ON invoices(customer_id);
CREATE INDEX ix_invoices_date       ON invoices(invoice_date);
CREATE INDEX ix_lines_invoice       ON invoice_lines(invoice_id);
CREATE INDEX ix_lines_product       ON invoice_lines(product_id);
CREATE INDEX ix_shipments_invoice   ON shipments(invoice_id);
CREATE INDEX ix_shipments_carrier   ON shipments(carrier);
