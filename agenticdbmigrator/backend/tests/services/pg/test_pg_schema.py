import pytest

from app.models.schemas import ColumnMetadata, TableMetadata
from app.services.pg.ddl import generate_ddl
from app.services.pg.schema_compare import compare_schemas
from app.services.pg.type_map import compare_types, map_type, to_snake


def col(name, dtype, nullable=True, pk=False, fk=None):
    return ColumnMetadata(name=name, data_type=dtype, nullable=nullable, is_primary_key=pk,
                          is_foreign_key=bool(fk), references_table=fk[0] if fk else None,
                          references_column=fk[1] if fk else None)


def table(name, *cols):
    return TableMetadata(name=name, estimated_row_count=0, columns=list(cols), indexes=[])


@pytest.mark.parametrize("src,expected", [
    ("dbo.iVerifyCase", "i_verify_case"), ("TATReport", "tat_report"), ("LastName", "last_name"),
    ("SSN", "ssn"), ("dbo.Customers", "customers"),
])
def test_to_snake(src, expected):
    assert to_snake(src) == expected


@pytest.mark.parametrize("src,expected", [
    ("money", "numeric(19,4)"), ("image", "bytea"), ("varbinary(max)", "bytea"), ("text", "text"),
    ("nvarchar(max)", "text"), ("nvarchar(50)", "varchar(50)"), ("bit", "boolean"), ("tinyint", "smallint"),
    ("decimal(18,2)", "numeric(18,2)"), ("datetime", "timestamp(3)"), ("uniqueidentifier", "uuid"),
])
def test_map_type(src, expected):
    assert map_type(src).sql == expected


def test_unknown_and_rowversion_are_lossy():
    assert map_type("hierarchyid").lossy and map_type("timestamp").lossy


@pytest.mark.parametrize("src,dst,level", [
    ("money", "numeric(19,4)", "exact"), ("varchar(200)", "character varying(100)", "lossy"),
    ("varchar(50)", "character varying(200)", "compatible"), ("int", "bigint", "compatible"),
    ("int", "uuid", "lossy"), ("int", "bytea", "incompatible"), ("int", "text", "compatible"), ("decimal(18,4)", "numeric(10,2)", "lossy"),
])
def test_compare_types(src, dst, level):
    assert compare_types(src, dst)[0] == level


def test_compare_schemas_reports_all_kinds_of_gap():
    src = [
        table("dbo.Customers", col("CustomerId", "int", False, True), col("FullName", "varchar(200)", True),
              col("Balance", "money")),
        table("dbo.Orders", col("OrderId", "int", False, True), col("CustomerId", "int", False, fk=("dbo.Customers", "CustomerId"))),
        table("dbo.Customers_old", col("Id", "int")),
        table("dbo.NoKey", col("A", "int")),
    ]
    dest = [
        table("customers", col("customer_id", "integer", False, True), col("full_name", "character varying(100)", False),
              col("extra", "text")),
        table("orders", col("order_id", "integer", False, True), col("customer_id", "integer", False)),
        table("brand_new", col("id", "integer", False, True)),
    ]
    r = compare_schemas(src, dest)
    by = {t.source: t for t in r.tables}
    assert by["dbo.Customers"].status == "matched" and by["dbo.NoKey"].status == "missing_in_destination"
    assert by["dbo.Customers_old"].looks_like_backup and not by["dbo.Customers"].looks_like_backup
    assert not by["dbo.NoKey"].source_has_pk
    name = {c.source: c for c in by["dbo.Customers"].columns}
    assert name["FullName"].type_level == "lossy"
    assert any("NOT NULL" in i for i in name["FullName"].issues)
    assert name["Balance"].status == "missing_in_destination"
    assert by["dbo.Customers"].destination_only_columns == ["extra"]
    assert any("foreign key" in i for c in by["dbo.Orders"].columns for i in c.issues)
    assert r.destination_only_tables == ["brand_new"]


def test_ddl_snake_case_pk_fk_and_exclude():
    src = [
        table("dbo.Customers", col("CustomerId", "int", False, True), col("Photo", "image")),
        table("dbo.Orders", col("OrderId", "int", False, True), col("CustomerId", "int", False, fk=("dbo.Customers", "CustomerId"))),
        table("dbo.Orders_old", col("Id", "int")),
    ]
    sql = generate_ddl(src, exclude={"dbo.Orders_old"})
    assert 'CREATE TABLE IF NOT EXISTS "public"."customers"' in sql and '"photo" bytea' in sql
    assert 'PRIMARY KEY ("order_id")' in sql
    assert 'ALTER TABLE "public"."orders" ADD FOREIGN KEY ("customer_id") REFERENCES "public"."customers" ("customer_id");' in sql
    assert "orders_old" not in sql
