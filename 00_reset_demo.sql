/*
Reset the demo database to a known-good baseline.
Purposefully keeps logical guarantees out of the physical schema so the contract gates can catch them.
*/

IF OBJECT_ID('dbo.orders', 'U') IS NOT NULL DROP TABLE dbo.orders;
IF OBJECT_ID('dbo.customers', 'U') IS NOT NULL DROP TABLE dbo.customers;
GO

CREATE TABLE dbo.customers (
    customer_id     INT           NOT NULL,
    customer_email  VARCHAR(255)  NOT NULL,
    customer_name   VARCHAR(255)  NOT NULL,
    CONSTRAINT PK_customers PRIMARY KEY (customer_id)
);
GO

CREATE TABLE dbo.orders (
    order_id        INT           NOT NULL,
    customer_id     INT           NOT NULL,
    customer_email  VARCHAR(255)  NOT NULL,
    order_date      DATE          NOT NULL,
    ship_date       DATE          NOT NULL,
    price           DECIMAL(10,2) NOT NULL,
    order_total     DECIMAL(10,2) NOT NULL,
    [year]          INT           NOT NULL
);
GO
