/* Breakage: schema drift */
EXEC sp_rename 'dbo.orders.order_total', 'order_total_amount', 'COLUMN';
GO
