-- Mock orders for tool-calling demos (lookup_order)
INSERT INTO orders (order_id, status, customer_id)
VALUES
    ('AC-1042', 'shipped', 'ACM-1042'),
    ('AC-2201', 'processing', 'ACM-2201'),
    ('AC-3308', 'delivered', 'ACM-3308')
ON CONFLICT (order_id) DO NOTHING;
