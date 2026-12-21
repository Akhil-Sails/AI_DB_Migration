IF DB_ID('ShopDemo') IS NOT NULL BEGIN ALTER DATABASE ShopDemo SET SINGLE_USER WITH ROLLBACK IMMEDIATE; DROP DATABASE ShopDemo; END
CREATE DATABASE ShopDemo;
GO
USE ShopDemo;
GO
CREATE TABLE Categories (CategoryId INT IDENTITY PRIMARY KEY, Name NVARCHAR(80) NOT NULL);
CREATE TABLE Products (ProductId INT IDENTITY PRIMARY KEY, CategoryId INT NOT NULL REFERENCES Categories(CategoryId),
  Name NVARCHAR(120) NOT NULL, Price DECIMAL(10,2) NOT NULL, Stock INT NOT NULL);
CREATE TABLE Customers (CustomerId INT IDENTITY PRIMARY KEY, FullName NVARCHAR(120) NOT NULL,
  Email NVARCHAR(160) NOT NULL, City NVARCHAR(80), CreatedAt DATETIME2 NOT NULL DEFAULT SYSDATETIME());
CREATE TABLE Orders (OrderId INT IDENTITY PRIMARY KEY, CustomerId INT NOT NULL REFERENCES Customers(CustomerId),
  OrderDate DATETIME2 NOT NULL, Status NVARCHAR(20) NOT NULL, Total DECIMAL(12,2) NOT NULL);
CREATE TABLE OrderItems (OrderItemId INT IDENTITY PRIMARY KEY, OrderId INT NOT NULL REFERENCES Orders(OrderId),
  ProductId INT NOT NULL, Quantity INT NOT NULL, UnitPrice DECIMAL(10,2) NOT NULL); -- ProductId has no FK on purpose (implied relationship)
CREATE TABLE Reviews (ReviewId INT IDENTITY PRIMARY KEY, ProductId INT NOT NULL, CustomerId INT NOT NULL,
  Rating INT NOT NULL, Body NVARCHAR(400)); -- no FKs on purpose
GO
INSERT Categories(Name) VALUES ('Books'),('Electronics'),('Home'),('Toys');
INSERT Products(CategoryId,Name,Price,Stock) SELECT (n%4)+1, CONCAT('Product ',n), 5+n%95, 10+n%200 FROM (SELECT TOP 40 ROW_NUMBER() OVER(ORDER BY object_id) n FROM sys.objects) t;
INSERT Customers(FullName,Email,City) SELECT CONCAT('Customer ',n), CONCAT('cust',n,'@example.com'), CHOOSE((n%4)+1,'Austin','Berlin','Chennai','Dublin') FROM (SELECT TOP 200 ROW_NUMBER() OVER(ORDER BY a.object_id) n FROM sys.objects a CROSS JOIN sys.objects b) t;
INSERT Orders(CustomerId,OrderDate,Status,Total) SELECT (n%200)+1, DATEADD(DAY,-n%365,SYSDATETIME()), CHOOSE((n%3)+1,'NEW','SHIPPED','DONE'), 20+n%300 FROM (SELECT TOP 500 ROW_NUMBER() OVER(ORDER BY a.object_id) n FROM sys.objects a CROSS JOIN sys.objects b) t;
INSERT OrderItems(OrderId,ProductId,Quantity,UnitPrice) SELECT (n%500)+1, (n%40)+1, 1+n%5, 5+n%95 FROM (SELECT TOP 1500 ROW_NUMBER() OVER(ORDER BY a.object_id) n FROM sys.objects a CROSS JOIN sys.objects b) t;
INSERT Reviews(ProductId,CustomerId,Rating,Body) SELECT (n%40)+1, (n%200)+1, 1+n%5, CONCAT('Review text ',n) FROM (SELECT TOP 300 ROW_NUMBER() OVER(ORDER BY a.object_id) n FROM sys.objects a CROSS JOIN sys.objects b) t;
GO
