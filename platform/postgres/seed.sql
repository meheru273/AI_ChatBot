-- Development seed data. Idempotent: safe to run on every `compose up`.
-- Runs as the owner role, which bypasses row-level security.
--
-- Two tenants on purpose: isolation can only be tested when there is
-- something to be isolated from.

INSERT INTO tenants (id, name) VALUES
    ('banchan',   'Banchan Korean Kitchen'),
    ('seoulbird', 'Seoul Bird Chicken')
ON CONFLICT (id) DO NOTHING;

INSERT INTO branches (tenant_id, name, postcode) VALUES
    ('banchan',   'West Drayton', 'UB7 8AG'),
    ('banchan',   'Uxbridge',     'UB8 1JN'),
    ('banchan',   'Hayes',        'UB3 4BX'),
    ('seoulbird', 'Camden',       'NW1 8NH')
ON CONFLICT (tenant_id, name) DO NOTHING;
