-- Ambient agents (phase 7): what a recall touches, and the actions agents
-- propose for a person to approve.

-- What we actually buy under an ingredient: brand, pack, producer code. A
-- recall names products, not ingredients, so this is what it is matched against.
ALTER TABLE ingredients ADD COLUMN stocked_products text NOT NULL DEFAULT '';

-- Recipes: which dishes use an ingredient. Keyed by dish name, because the
-- menu is Mongo's and its ids differ between environments.
CREATE TABLE dish_ingredients (
    tenant_id     text NOT NULL,
    dish          text NOT NULL,
    ingredient_id text NOT NULL,
    PRIMARY KEY (tenant_id, dish, ingredient_id),
    FOREIGN KEY (tenant_id, ingredient_id) REFERENCES ingredients (tenant_id, id)
);

-- One row per proposed action. The row is the approval queue and the record of
-- who decided what; the workflow's own state lives in its checkpoint thread.
CREATE TABLE agent_actions (
    tenant_id       text NOT NULL REFERENCES tenants (id),
    id              uuid NOT NULL DEFAULT gen_random_uuid(),
    idempotency_key text NOT NULL,              -- e.g. recall:FSA-FAFA-03-2026:<modified>
    thread_id       text NOT NULL,              -- the workflow run waiting on it
    kind            text NOT NULL,              -- take_off_sale | ...
    summary         text NOT NULL,              -- what the manager reads
    payload         jsonb NOT NULL,             -- exactly what will be done
    status          text NOT NULL DEFAULT 'pending' CHECK (status IN
        ('pending', 'approved', 'rejected', 'executed', 'failed', 'undone')),
    created_at      timestamptz NOT NULL DEFAULT now(),
    decided_by      text,
    decided_at      timestamptz,
    note            text,
    finished_at     timestamptz,
    PRIMARY KEY (tenant_id, id),
    UNIQUE (tenant_id, idempotency_key)
);

ALTER TABLE dish_ingredients ENABLE ROW LEVEL SECURITY;
ALTER TABLE dish_ingredients FORCE  ROW LEVEL SECURITY;
ALTER TABLE agent_actions    ENABLE ROW LEVEL SECURITY;
ALTER TABLE agent_actions    FORCE  ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON dish_ingredients
    USING (tenant_id = current_setting('app.tenant_id', true));
CREATE POLICY tenant_isolation ON agent_actions
    USING (tenant_id = current_setting('app.tenant_id', true));
