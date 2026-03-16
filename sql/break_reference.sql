/* Breakage: orphan reference + date rule + negative total in one row */
INSERT INTO dbo.orders (order_id, customer_id, customer_email, order_date, ship_date, price, order_total, [year]) VALUES
(2001, 999, 'nobody@example.com', '2025-01-20', '2025-01-19', 10.00, -1.00, 2025);
GO
