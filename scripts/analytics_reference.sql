-- SQLite only. Each section returns values in the contract's declared order.
-- @artist_catalog
select r.ArtistId, count(distinct a.AlbumId), count(t.TrackId)
from Artist r left join Album a using(ArtistId) left join Track t using(AlbumId)
group by r.ArtistId;

-- @long_tracks
select GenreId, count(*), sum(Milliseconds) from Track
where GenreId is not null and Milliseconds>300000 group by GenreId;

-- @buyer_spend
select CustomerId, count(*), round(sum(Total)*100) from Invoice
group by CustomerId having count(*)>=5;

-- @country_sales
select BillingCountry, count(distinct CustomerId), round(sum(Total)*100)
from Invoice group by BillingCountry;

-- @monthly_sales
select substr(InvoiceDate,1,7), count(*), round(sum(Total)*100)
from Invoice group by 1;

-- @unsold_tracks
select TrackId, AlbumId from Track
where not exists (select 1 from InvoiceLine l where l.TrackId=Track.TrackId);

-- @genre_leaders
select GenreId, TrackId, Milliseconds from Track t where GenreId is not null and
(select count(*) from Track u where u.GenreId=t.GenreId and
(u.Milliseconds>t.Milliseconds or (u.Milliseconds=t.Milliseconds and u.TrackId<t.TrackId)))<2;

-- @support_book
select e.EmployeeId, count(c.CustomerId), count(distinct c.Country)
from Employee e left join Customer c on c.SupportRepId=e.EmployeeId group by 1;

-- @playlist_mix
select PlaylistId, count(distinct GenreId), count(distinct TrackId)
from PlaylistTrack join Track using(TrackId) group by 1 having count(distinct TrackId)>=10;

-- @album_prices
select AlbumId, count(*), round(sum(UnitPrice)*100) from Track
where AlbumId is not null group by AlbumId having count(*)>8;

-- @repeat_sales
select TrackId, count(distinct CustomerId), sum(Quantity)
from Invoice join InvoiceLine using(InvoiceId) group by TrackId having count(distinct CustomerId)>1;

-- @first_bill
select CustomerId, InvoiceId, round(Total*100) from Invoice x where InvoiceId=(
select InvoiceId from Invoice where CustomerId=x.CustomerId order by InvoiceDate, InvoiceId limit 1);

-- @format_sales
select MediaTypeId, sum(Quantity), round(sum(Quantity*l.UnitPrice)*100)
from InvoiceLine l join Track using(TrackId) group by MediaTypeId;

-- @multi_album
select ArtistId, count(distinct GenreId), count(distinct AlbumId)
from Album join Track using(AlbumId) group by ArtistId having count(distinct GenreId)>1;

-- @large_bills
select InvoiceId, count(*), count(distinct TrackId)
from InvoiceLine group by InvoiceId having count(*)>=6;

-- @reorder_list
select ProductID, ReorderLevel-UnitsInStock-UnitsOnOrder from Products
where Discontinued=0 and ReorderLevel>UnitsInStock+UnitsOnOrder;

-- @category_stock
select CategoryID, count(*), round(sum(UnitPrice*UnitsInStock)*100)
from Products where Discontinued=0 group by CategoryID;

-- @customer_orders
select CustomerID, count(OrderID), coalesce(round(sum(Freight)*100),0)
from Customers left join Orders using(CustomerID) group by CustomerID;

-- @late_orders
select EmployeeID, count(*) from Orders
where datetime(ShippedDate)>datetime(RequiredDate) group by EmployeeID;

-- @shipper_stats
select ShipVia, count(*), count(distinct ShipCountry) from Orders group by ShipVia;

-- @supplier_range
select SupplierID, count(distinct CategoryID), count(*) from Products
group by SupplierID having count(distinct CategoryID)>=2;

-- @discount_units
select ProductID, count(distinct OrderID), sum(Quantity) from [Order Details]
where Discount>0 group by ProductID;

-- @order_gross
select OrderID, count(*), round(sum(UnitPrice*Quantity)*100) from [Order Details]
group by OrderID having count(*)>=4;

-- @best_sellers
with totals as (select CategoryID, ProductID, sum(Quantity) n
from Products join [Order Details] using(ProductID) group by CategoryID, ProductID)
select CategoryID, ProductID, n from totals t where ProductID in
(select ProductID from totals where CategoryID=t.CategoryID order by n desc, ProductID limit 3);

-- @territory_staff
select RegionID, count(distinct TerritoryID), count(distinct EmployeeID)
from Territories left join EmployeeTerritories using(TerritoryID) group by RegionID;

-- @last_order
select CustomerID, OrderID, round(Freight*100) from
(select *, row_number() over(partition by CustomerID order by datetime(OrderDate) desc, OrderID desc) pos
from Orders where CustomerID is not null) where pos=1;

-- @international_orders
select CustomerID, count(*), count(distinct ShipCountry)
from Customers join Orders using(CustomerID) where Country<>ShipCountry group by CustomerID;

-- @monthly_freight
select substr(OrderDate,1,7), count(*), round(sum(Freight)*100)
from Orders group by 1;

-- @basket_pairs
select a.ProductID,b.ProductID,count(distinct a.OrderID)
from [Order Details] a join [Order Details] b using(OrderID)
where a.ProductID<b.ProductID group by 1,2 having count(distinct a.OrderID)>=5;

-- @employee_customers
select EmployeeID, count(distinct CustomerID), count(*) from Orders
group by EmployeeID having count(distinct CustomerID)>=10;
