-- Tenancy: the pool model (shared tables + row-level security).
--
-- Every tenant-owned table carries tenant_id. The application sets the
-- current tenant per transaction:
--
--     SELECT set_config('app.tenant_id', 'banchan', true);
--
-- and Postgres filters every query by it. If the setting is missing,
-- current_setting(..., true) returns NULL, `tenant_id = NULL` matches nothing,
-- and the query sees zero rows: forgetting to set a tenant fails closed.

CREATE TABLE tenants (
    id         text PRIMARY KEY CHECK (id ~ '^[a-z][a-z0-9-]*$'),  -- slug, e.g. 'banchan'
    name       text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE branches (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id  text NOT NULL REFERENCES tenants (id),
    name       text NOT NULL,
    postcode   text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, name)
);

-- Without FORCE, the table owner would bypass the policies. app_user is not
-- the owner, but FORCE keeps the guarantee if ownership ever changes.
ALTER TABLE tenants  ENABLE ROW LEVEL SECURITY;
ALTER TABLE tenants  FORCE  ROW LEVEL SECURITY;
ALTER TABLE branches ENABLE ROW LEVEL SECURITY;
ALTER TABLE branches FORCE  ROW LEVEL SECURITY;

-- A policy with only USING also applies it as WITH CHECK, so a tenant can
-- neither read nor write another tenant's rows.
CREATE POLICY tenant_isolation ON tenants
    USING (id = current_setting('app.tenant_id', true));
CREATE POLICY tenant_isolation ON branches
    USING (tenant_id = current_setting('app.tenant_id', true));

GRANT USAGE ON SCHEMA public TO app_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON tenants, branches TO app_user;
-- Tables created by later migrations get the same grants automatically.
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO app_user;
