-- Inventory: what each branch holds, and the purchase orders the copilot drafts.
--
-- Ingredients name the supplier product code from the spec sheets (phase 2),
-- which is the link from "this branch is low on X" to "this is the supplier
-- document for X".

CREATE TABLE ingredients (
    tenant_id     text NOT NULL REFERENCES tenants (id),
    id            text NOT NULL,              -- e.g. gochujang
    name          text NOT NULL,
    unit          text NOT NULL,              -- the unit stock is counted in
    supplier      text NOT NULL,
    product_code  text NOT NULL,
    PRIMARY KEY (tenant_id, id)
);

CREATE TABLE stock_levels (
    tenant_id     text NOT NULL,
    branch_id     uuid NOT NULL REFERENCES branches (id),
    ingredient_id text NOT NULL,
    on_hand       numeric NOT NULL CHECK (on_hand >= 0),
    par_level     numeric NOT NULL CHECK (par_level > 0),   -- reorder below this
    counted_at    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, branch_id, ingredient_id),
    FOREIGN KEY (tenant_id, ingredient_id) REFERENCES ingredients (tenant_id, id)
);

-- Writes carry an idempotency key, unique per tenant: an agent that retries a
-- call after a timeout gets the order it already placed back, not a second one.
CREATE TABLE purchase_orders (
    tenant_id       text NOT NULL,
    id              uuid NOT NULL DEFAULT gen_random_uuid(),
    idempotency_key text NOT NULL,
    branch_id       uuid NOT NULL REFERENCES branches (id),
    ingredient_id   text NOT NULL,
    quantity        numeric NOT NULL CHECK (quantity > 0),
    status          text NOT NULL DEFAULT 'draft',   -- a human approves it (phase 7)
    created_at      timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, id),
    UNIQUE (tenant_id, idempotency_key),
    FOREIGN KEY (tenant_id, ingredient_id) REFERENCES ingredients (tenant_id, id)
);

ALTER TABLE ingredients     ENABLE ROW LEVEL SECURITY;
ALTER TABLE ingredients     FORCE  ROW LEVEL SECURITY;
ALTER TABLE stock_levels    ENABLE ROW LEVEL SECURITY;
ALTER TABLE stock_levels    FORCE  ROW LEVEL SECURITY;
ALTER TABLE purchase_orders ENABLE ROW LEVEL SECURITY;
ALTER TABLE purchase_orders FORCE  ROW LEVEL SECURITY;

CREATE POLICY tenant_isolation ON ingredients
    USING (tenant_id = current_setting('app.tenant_id', true));
CREATE POLICY tenant_isolation ON stock_levels
    USING (tenant_id = current_setting('app.tenant_id', true));
CREATE POLICY tenant_isolation ON purchase_orders
    USING (tenant_id = current_setting('app.tenant_id', true));
