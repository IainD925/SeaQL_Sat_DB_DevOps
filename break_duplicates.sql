/* Breakage: duplicate logical primary key */
INSERT INTO dbo.orders (order_id, customer_id, customer_email, order_date, ship_date, price, order_total, [year]) VALUES
(1006, 3, 'carol@example.com', '2025-01-20', '2025-01-21', 14.00, 14.00, 2025);
GO
