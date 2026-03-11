/* Seed valid baseline data for the demo */

DELETE FROM dbo.orders;
DELETE FROM dbo.customers;
GO

INSERT INTO dbo.customers (customer_id, customer_email, customer_name) VALUES
(1, 'alice@example.com', 'Alice'),
(2, 'bob@example.com', 'Bob'),
(3, 'carol@example.com', 'Carol');
GO

INSERT INTO dbo.orders (order_id, customer_id, customer_email, order_date, ship_date, price, order_total, [year]) VALUES
(1001, 1, 'alice@example.com', '2025-01-10', '2025-01-12', 10.00, 10.00, 2025),
(1002, 1, 'alice@example.com', '2025-01-11', '2025-01-12', 12.50, 12.50, 2025),
(1003, 2, 'bob@example.com',   '2025-01-12', '2025-01-14',  9.99,  9.99, 2025),
(1004, 2, 'bob@example.com',   '2025-01-14', '2025-01-15', 19.00, 19.00, 2025),
(1005, 3, 'carol@example.com', '2025-01-15', '2025-01-16',  5.00,  5.00, 2025),
(1006, 3, 'carol@example.com', '2025-01-16', '2025-01-18', 14.00, 14.00, 2025);
GO
