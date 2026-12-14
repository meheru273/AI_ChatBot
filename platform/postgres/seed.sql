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

-- Inventory (phase 4). Product codes match the supplier spec sheets in
-- data/supplier_docs, except rice cakes, which has no sheet. Stock is set so each branch has something below par:
-- Uxbridge is short of gochujang and rice cakes, Hayes of sesame oil.
INSERT INTO ingredients (tenant_id, id, name, unit, supplier, product_code) VALUES
    ('banchan', 'gochujang',      'Gochujang red pepper paste', 'kg tub',   'Hanok Pantry Ltd',        'HP-GOC-1K'),
    ('banchan', 'soy-sauce',      'Naturally brewed soy sauce', '1.8 l bottle', 'Hanok Pantry Ltd',    'HP-SOY-18'),
    ('banchan', 'sesame-oil',     'Toasted sesame oil',         'litre',    'Golden Mill Oils',        'GM-SES-1L'),
    ('banchan', 'glass-noodles',  'Sweet potato glass noodles', 'kg',       'Seoul Pantry Wholesale',  'SP-DMY-1K'),
    ('banchan', 'seafood-mix',    'Frozen seafood mix',         'kg',       'Han River Seafood Ltd',   'HR-SEA-MIX'),
    ('banchan', 'condensed-milk', 'Sweetened condensed milk',   '397 g can', 'Dairyfields Foodservice', 'DF-SCM-397'),
    ('banchan', 'hotteok-mix',    'Hotteok sweet filling mix',  '2 kg bag', 'Nutty Grains Co',         'NG-HOT-2K'),
    ('banchan', 'rice-cakes',     'Tteok rice cakes',           'kg',       'Seoul Pantry Wholesale',  'SP-TTK-1K')
ON CONFLICT (tenant_id, id) DO NOTHING;

INSERT INTO stock_levels (tenant_id, branch_id, ingredient_id, on_hand, par_level)
SELECT 'banchan', b.id, s.ingredient_id, s.on_hand, s.par_level
FROM branches b
JOIN (VALUES
    ('West Drayton', 'gochujang', 6, 4),  ('West Drayton', 'soy-sauce', 5, 3),
    ('West Drayton', 'sesame-oil', 4, 3), ('West Drayton', 'glass-noodles', 5, 4),
    ('West Drayton', 'seafood-mix', 8, 6), ('West Drayton', 'condensed-milk', 12, 8),
    ('West Drayton', 'hotteok-mix', 3, 2), ('West Drayton', 'rice-cakes', 9, 6),
    ('Uxbridge', 'gochujang', 1, 4),      ('Uxbridge', 'soy-sauce', 4, 3),
    ('Uxbridge', 'sesame-oil', 3, 3),     ('Uxbridge', 'glass-noodles', 4, 3),
    ('Uxbridge', 'seafood-mix', 5, 4),    ('Uxbridge', 'condensed-milk', 9, 6),
    ('Uxbridge', 'hotteok-mix', 2, 2),    ('Uxbridge', 'rice-cakes', 2, 6),
    ('Hayes', 'gochujang', 5, 3),         ('Hayes', 'soy-sauce', 3, 2),
    ('Hayes', 'sesame-oil', 0.5, 2),      ('Hayes', 'glass-noodles', 3, 3),
    ('Hayes', 'seafood-mix', 4, 4),       ('Hayes', 'condensed-milk', 7, 5),
    ('Hayes', 'hotteok-mix', 2, 1),       ('Hayes', 'rice-cakes', 6, 4)
) AS s (branch, ingredient_id, on_hand, par_level) ON b.name = s.branch
WHERE b.tenant_id = 'banchan'
ON CONFLICT (tenant_id, branch_id, ingredient_id) DO NOTHING;

-- Recall responder (phase 7). Three more ingredients, and the products we buy.
-- The products for these three are real ones that real FSA alerts name, so
-- replaying those alerts finds something. That Banchan stocks them is invented.
INSERT INTO ingredients (tenant_id, id, name, unit, supplier, product_code) VALUES
    ('banchan', 'eggs',          'Shell eggs',            'tray of 30', 'Colne Valley Catering', 'CV-EGG-30'),
    ('banchan', 'chilli-powder', 'Chilli powder',         '1 kg bag',   'Colne Valley Catering', 'CV-CHI-1K'),
    ('banchan', 'sesame-seeds',  'Hulled sesame seeds',   '500 g bag',  'Colne Valley Catering', 'CV-SES-500')
ON CONFLICT (tenant_id, id) DO NOTHING;

INSERT INTO stock_levels (tenant_id, branch_id, ingredient_id, on_hand, par_level)
SELECT 'banchan', b.id, i.id, 4, 3
FROM branches b, (VALUES ('eggs'), ('chilli-powder'), ('sesame-seeds')) AS i (id)
WHERE b.tenant_id = 'banchan'
ON CONFLICT (tenant_id, branch_id, ingredient_id) DO NOTHING;

UPDATE ingredients i SET stocked_products = p.products
FROM (VALUES
    ('gochujang',      'Hanok Pantry Gochujang 1 kg tub'),
    ('soy-sauce',      'Hanok Pantry Naturally Brewed Soy Sauce 1.8 l'),
    ('sesame-oil',     'Golden Mill Toasted Sesame Oil 1 l'),
    ('glass-noodles',  'Seoul Pantry Dangmyeon 1 kg'),
    ('seafood-mix',    'Han River Frozen Seafood Mix (squid, mussels, prawns)'),
    ('condensed-milk', 'Dairyfields Sweetened Condensed Milk 397 g'),
    ('hotteok-mix',    'Nutty Grains Hotteok Filling Mix 2 kg'),
    ('rice-cakes',     'Seoul Pantry Tteok 1 kg'),
    ('eggs',           'Shell eggs, imported, producer Yasensvit Ltd, egg stamp 3UA1012066'),
    ('chilli-powder',  'Heera Chilli Powder Extra Hot'),
    ('sesame-seeds',   'Holland and Barrett Hulled Sesame Seeds')
) AS p (id, products)
WHERE i.tenant_id = 'banchan' AND i.id = p.id AND i.stocked_products = '';

INSERT INTO dish_ingredients (tenant_id, dish, ingredient_id) VALUES
    ('banchan', 'Tofu Bibim Set', 'eggs'),          ('banchan', 'Bibimbap', 'eggs'),
    ('banchan', 'Sundubu Stew', 'eggs'),            ('banchan', 'Gimbap', 'eggs'),
    ('banchan', 'Haemul Pajeon', 'eggs'),
    ('banchan', 'Bibimbap', 'gochujang'),           ('banchan', 'Tofu Bibim Set', 'gochujang'),
    ('banchan', 'Spicy Pork Set', 'gochujang'),     ('banchan', 'Spicy Pork Bowl', 'gochujang'),
    ('banchan', 'Sweet & Spicy Chicken', 'gochujang'), ('banchan', 'Tteokbokki', 'gochujang'),
    ('banchan', 'Kimchi', 'chilli-powder'),         ('banchan', 'Kimchi Jjigae', 'chilli-powder'),
    ('banchan', 'Sundubu Stew', 'chilli-powder'),
    ('banchan', 'Sweet & Spicy Chicken', 'sesame-seeds'), ('banchan', 'Gimbap', 'sesame-seeds'),
    ('banchan', 'Bulgogi Beef Set', 'soy-sauce'),   ('banchan', 'Bulgogi Bowl', 'soy-sauce'),
    ('banchan', 'Soy Garlic Chicken', 'soy-sauce'), ('banchan', 'Soy-Garlic Chicken Set', 'soy-sauce'),
    ('banchan', 'Japchae', 'soy-sauce'),            ('banchan', 'Japchae', 'glass-noodles'),
    ('banchan', 'Japchae', 'sesame-oil'),           ('banchan', 'Gimbap', 'sesame-oil'),
    ('banchan', 'Bibimbap', 'sesame-oil'),          ('banchan', 'Tteokbokki', 'rice-cakes'),
    ('banchan', 'Haemul Pajeon', 'seafood-mix'),    ('banchan', 'Sundubu Stew', 'seafood-mix'),
    ('banchan', 'Patbingsu', 'condensed-milk'),     ('banchan', 'Hotteok', 'hotteok-mix')
ON CONFLICT DO NOTHING;
