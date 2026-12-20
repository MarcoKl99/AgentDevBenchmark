BEGIN;

-- 10 product categories
INSERT INTO categories (name, description)
SELECT
    'Category ' || lpad(g::text, 2, '0'),
    'Synthetic product category ' || g
FROM generate_series(1, 10) AS g;

-- 500 products, round-robin over the categories
INSERT INTO products (category_id, sku, name, price, stock)
SELECT
    1 + (g % 10),
    'SKU-' || lpad(g::text, 6, '0'),
    'Product ' || g,
    ((g * 137) % 4900 + 100)::numeric / 100,
    (g * 7) % 200
FROM generate_series(1, 500) AS g;

-- 205 customers (201-205 deliberately have no orders)
INSERT INTO customers (first_name, last_name, email, country)
SELECT
    'First' || g,
    'Last' || g,
    'customer' || g || '@example.com',
    (ARRAY['CH', 'DE', 'US', 'GB', 'FR'])[1 + (g % 5)]
FROM generate_series(1, 205) AS g;

-- 2000 orders, spread over 2025
INSERT INTO orders (customer_id, status, ordered_at)
SELECT
    1 + (g % 200),
    (ARRAY['PENDING', 'PAID', 'SHIPPED', 'CANCELLED'])[1 + (g % 4)],
    TIMESTAMPTZ '2025-01-01 00:00:00+00' + (g || ' hours')::interval
FROM generate_series(1, 2000) AS g;

-- 3 line items per order (deterministic, unique per order)
INSERT INTO order_items (order_id, product_id, quantity, unit_price)
SELECT
    o.id,
    p.id,
    (o.id + p.id) % 4 + 1,
    p.price
FROM orders AS o
CROSS JOIN generate_series(0, 2) AS i
JOIN products AS p ON p.id = 1 + ((o.id * 13 + i) % 500);

COMMIT;
