-- Sales aggregates, written by the stream aggregator from orders.v1.
--
-- Exactly-once *effect* on top of at-least-once delivery: the aggregator
-- records each order_id in processed_orders and updates the windows in the
-- same transaction, and commits its Kafka offset only afterwards. A message
-- redelivered after a crash hits the primary key, inserts nothing, and so
-- adds nothing to the windows.

CREATE TABLE processed_orders (
    tenant_id    text NOT NULL REFERENCES tenants (id),
    order_id     uuid NOT NULL,
    processed_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, order_id)
);

-- Tumbling 15-minute windows by event time (placed_at), per branch.
CREATE TABLE sales_windows (
    tenant_id     text NOT NULL REFERENCES tenants (id),
    branch_id     uuid NOT NULL REFERENCES branches (id),
    window_start  timestamptz NOT NULL,
    order_count   integer NOT NULL,
    revenue_pence bigint NOT NULL,
    updated_at    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, branch_id, window_start)
);

-- The same windows broken down by dish, for "what sold" questions.
CREATE TABLE item_sales_windows (
    tenant_id     text NOT NULL REFERENCES tenants (id),
    branch_id     uuid NOT NULL REFERENCES branches (id),
    window_start  timestamptz NOT NULL,
    menu_item_id  text NOT NULL,
    item_name     text NOT NULL,
    quantity      integer NOT NULL,
    revenue_pence bigint NOT NULL,
    PRIMARY KEY (tenant_id, branch_id, window_start, menu_item_id)
);

ALTER TABLE processed_orders   ENABLE ROW LEVEL SECURITY;
ALTER TABLE processed_orders   FORCE  ROW LEVEL SECURITY;
ALTER TABLE sales_windows      ENABLE ROW LEVEL SECURITY;
ALTER TABLE sales_windows      FORCE  ROW LEVEL SECURITY;
ALTER TABLE item_sales_windows ENABLE ROW LEVEL SECURITY;
ALTER TABLE item_sales_windows FORCE  ROW LEVEL SECURITY;

CREATE POLICY tenant_isolation ON processed_orders
    USING (tenant_id = current_setting('app.tenant_id', true));
CREATE POLICY tenant_isolation ON sales_windows
    USING (tenant_id = current_setting('app.tenant_id', true));
CREATE POLICY tenant_isolation ON item_sales_windows
    USING (tenant_id = current_setting('app.tenant_id', true));
