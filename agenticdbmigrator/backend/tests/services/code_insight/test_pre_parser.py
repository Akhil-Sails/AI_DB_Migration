"""Tests for StructureExtractor and models helpers."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from app.services.code_insight.adapters.base import RawSource
from app.services.code_insight.models import (
    Child,
    DocumentShape,
    JoinSignal,
    document_shapes_to_hints,
)
from app.services.code_insight.pre_parser import StructureExtractor

EXTRACTOR = StructureExtractor()

# ── Fixtures ──────────────────────────────────────────────────────────────────

EDMX_XML = """\
<?xml version="1.0" encoding="utf-8"?>
<edmx:Edmx Version="3.0" xmlns:edmx="http://schemas.microsoft.com/ado/2009/11/edmx">
  <edmx:Runtime>
    <edmx:ConceptualModels>
      <Schema Namespace="Model" xmlns="http://schemas.microsoft.com/ado/2009/11/edm">
        <Association Name="Patient_Prescription">
          <End Role="Patient"       Type="Model.Patient"       Multiplicity="1" />
          <End Role="Prescription"  Type="Model.Prescription"  Multiplicity="*" />
        </Association>
        <Association Name="Patient_Address">
          <End Role="Patient"   Type="Model.Patient"   Multiplicity="1" />
          <End Role="Address"   Type="Model.Address"   Multiplicity="0..1" />
        </Association>
      </Schema>
    </edmx:ConceptualModels>
  </edmx:Runtime>
</edmx:Edmx>
"""

SP_SQL = """\
SELECT p.PatientID, p.LastName, a.Street
FROM   Patient p
JOIN   PatientAddress a ON p.PatientID = a.PatientID
WHERE  p.StatusID = @StatusID
AND    p.LastName LIKE '%@Name%'
AND    p.DOB BETWEEN @Start AND @End
ORDER BY p.LastName
"""

CS_LINQ = """\
var result = _context.Patients
    .Include(p => p.Prescriptions)
        .ThenInclude(rx => rx.PrescriptionDetails)
    .Include(p => p.Address)
    .Where(p => p.Active)
    .ToList();
"""

MULTI_INCLUDE_CS = """\
var result = _context.Orders
    .Include(o => o.Items)
        .ThenInclude(i => i.Product)
    .Include(o => o.Customer)
        .ThenInclude(c => c.Address)
    .ToList();
"""


def _raw(text: str, source_type: str = "stored_proc", modified_at: float | None = None) -> RawSource:
    return RawSource(
        name="test_source",
        source_type=source_type,
        text=text,
        modified_at=modified_at if modified_at is not None else time.time() - 3600,
    )


# ── Story 15.1: non-base-table join classification (from_kind / to_kind) ──────

_FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "stored_procs"


def _fixture(filename: str) -> RawSource:
    return _raw((_FIXTURES / filename).read_text(encoding="utf-8"))


def _excluded(j: JoinSignal) -> bool:
    return j.from_kind != "base_table" or j.to_kind != "base_table"


def test_insert_customer_orders_all_joins_excluded() -> None:
    payload = EXTRACTOR.parse_sql(_fixture("website_insert_customer_orders.sql"))
    assert payload.joins, "expected at least one captured join"
    assert all(_excluded(j) for j in payload.joins)


def test_tvp_readonly_param_resolved_from_signature() -> None:
    # @OrderLines is a READONLY TVP param; its ON-clause alias `ol` must classify local.
    payload = EXTRACTOR.parse_sql(_fixture("website_insert_customer_orders.sql"))
    j = next(j for j in payload.joins if "stockitems" in (j.to_table or "").lower())
    assert j.from_kind == "local"


def test_mixed_tvp_to_base_table_join_is_excluded() -> None:
    # @OrderLines (TVP) -> Warehouse.StockItems (base): excluded, NOT table_unresolved.
    payload = EXTRACTOR.parse_sql(_fixture("website_insert_customer_orders.sql"))
    j = next(j for j in payload.joins if "stockitems" in (j.to_table or "").lower())
    assert j.from_kind == "local"
    assert j.to_kind == "base_table"


def test_invoice_proc_excludes_local_but_validates_base_joins() -> None:
    payload = EXTRACTOR.parse_sql(_fixture("website_invoice_customer_orders.sql"))
    # TVP/table-var/CTE joins are tagged non-base
    assert any(_excluded(j) for j in payload.joins)
    # CTE StockItemTotals excluded on the to-side
    cte = next(j for j in payload.joins if "stockitemtotals" in (j.to_table or "").lower())
    assert cte.to_kind == "local"
    # surgical guard: real base<->base joins survive
    base = [
        j for j in payload.joins
        if not _excluded(j)
        and "sales.orders" in (j.from_table or "").lower()
        and "sales.customers" in (j.to_table or "").lower()
    ]
    assert base, "Sales.Orders -> Sales.Customers must remain base<->base (validated)"
    selfj = [
        j for j in payload.joins
        if not _excluded(j)
        and "customers" in (j.from_table or "").lower()
        and "customers" in (j.to_table or "").lower()
    ]
    assert selfj, "Sales.Customers self-join must remain base<->base"


def test_table_variable_join_is_excluded() -> None:
    sql = (
        "DECLARE @Lines TABLE (StockItemID int, OrderID int);\n"
        "SELECT * FROM @Lines AS l\n"
        "INNER JOIN Warehouse.StockItems AS si ON l.StockItemID = si.StockItemID;"
    )
    payload = EXTRACTOR.parse_sql(_raw(sql))
    assert payload.joins and all(_excluded(j) for j in payload.joins)


def test_temp_table_join_is_excluded() -> None:
    sql = (
        "SELECT * FROM #Staging AS s\n"
        "INNER JOIN Sales.Orders AS o ON s.OrderID = o.OrderID;"
    )
    payload = EXTRACTOR.parse_sql(_raw(sql))
    assert payload.joins and all(_excluded(j) for j in payload.joins)


def test_system_catalog_join_is_excluded() -> None:
    sql = (
        "SELECT * FROM sys.indexes AS i\n"
        "INNER JOIN sys.tables AS t ON i.object_id = t.object_id;"
    )
    payload = EXTRACTOR.parse_sql(_raw(sql))
    assert payload.joins
    assert all(j.from_kind == "system" or j.to_kind == "system" for j in payload.joins)


def test_tvp_proc_with_no_joins_emits_nothing() -> None:
    payload = EXTRACTOR.parse_sql(_fixture("website_record_cold_room_temperatures.sql"))
    assert payload.joins == []


def test_excluded_joins_are_logged() -> None:
    # AC4: exclusions are counted and logged per source, never silently dropped.
    from loguru import logger

    captured: list[str] = []
    sink = logger.add(lambda m: captured.append(str(m)), level="INFO")
    try:
        EXTRACTOR.parse_sql(_fixture("website_insert_customer_orders.sql"))
    finally:
        logger.remove(sink)
    assert any("excluded" in m and "non-base-table" in m for m in captured)


# ── Alias scoping: a join's own alias must beat the contaminated global map ───

def test_join_local_alias_beats_contaminated_global_map() -> None:
    # Repro of the Configuration_ApplyFullTextIndexing false positive: alias `c` is
    # declared as [Application].Cities in one dynamic-SQL block and Sales.Customers in a
    # later one. The proc-global alias map is last-write-wins, so `c` -> Customers; the
    # Suppliers -> Cities join must NOT be hijacked into a phantom Suppliers -> Customers.
    sql = (
        "SET @SQL = N'\n"
        "SELECT s.SupplierID, c.CityName\n"
        "FROM Purchasing.Suppliers AS s\n"
        "INNER JOIN [Application].Cities AS c ON s.DeliveryCityID = c.CityID';\n"
        "EXECUTE(@SQL);\n"
        "SET @SQL = N'\n"
        "SELECT c.CustomerID\n"
        "FROM Sales.Customers AS c\n"
        "INNER JOIN [Application].Cities AS ct ON c.DeliveryCityID = ct.CityID';\n"
        "EXECUTE(@SQL);"
    )
    payload = EXTRACTOR.parse_sql(_raw(sql))
    supplier_join = next(
        j for j in payload.joins if "suppliers" in (j.from_table or "").lower()
    )
    assert "cities" in (supplier_join.to_table or "").lower()
    assert "customers" not in (supplier_join.to_table or "").lower()


def test_ambiguous_nonlocal_alias_marks_join_partial() -> None:
    # `c` is declared for two different tables (Customers, then Cities), so any join
    # whose NON-joined side is `c` can't be confidently resolved through the global map
    # -> degrade to partial (a non-blocking warning), never a confident critical.
    sql = (
        "SELECT 1 FROM Sales.Customers AS c "
        "INNER JOIN [Application].Cities AS ct ON c.DeliveryCityID = ct.CityID; "
        "SELECT 2 FROM [Application].Cities AS c "
        "INNER JOIN Sales.Orders AS o ON c.CityID = o.OrderID;"
    )
    payload = EXTRACTOR.parse_sql(_raw(sql))
    cities_join = next(j for j in payload.joins if "cities" in (j.to_table or "").lower())
    assert cities_join.partial is True


def test_unambiguous_nonlocal_alias_stays_confident() -> None:
    # `c` is ambiguous (Cities vs Customers), but the Suppliers->Cities join resolves `c`
    # join-locally (to Cities) and its OTHER side `s` is unambiguous -> NOT partial.
    sql = (
        "SELECT 1 FROM Purchasing.Suppliers AS s "
        "INNER JOIN [Application].Cities AS c ON s.DeliveryCityID = c.CityID; "
        "SELECT 2 FROM Sales.Customers AS c "
        "INNER JOIN [Application].Cities AS ct ON c.DeliveryCityID = ct.CityID;"
    )
    payload = EXTRACTOR.parse_sql(_raw(sql))
    supplier_join = next(j for j in payload.joins if "suppliers" in (j.from_table or "").lower())
    assert supplier_join.partial is False


# ── parse_edmx ────────────────────────────────────────────────────────────────

def test_parse_edmx_extracts_one_to_many() -> None:
    src = _raw(EDMX_XML, source_type="edmx_file")
    result = EXTRACTOR.parse_edmx(src)

    one_to_many = [r for r in result if r.cardinality == "one_to_many"]
    assert len(one_to_many) >= 1
    tables = {(r.from_table, r.to_table) for r in one_to_many}
    assert ("Prescription", "Patient") in tables


def test_parse_edmx_extracts_one_to_one() -> None:
    src = _raw(EDMX_XML, source_type="edmx_file")
    result = EXTRACTOR.parse_edmx(src)

    one_to_one = [r for r in result if r.cardinality == "one_to_one"]
    assert len(one_to_one) >= 1


def test_parse_edmx_source_type_is_edmx_association() -> None:
    src = _raw(EDMX_XML, source_type="edmx_file")
    result = EXTRACTOR.parse_edmx(src)

    assert all(r.source_type == "edmx_association" for r in result)


def test_parse_edmx_returns_empty_for_malformed_xml() -> None:
    src = _raw("<not valid xml <<<", source_type="edmx_file")
    result = EXTRACTOR.parse_edmx(src)

    assert result == []


def test_parse_edmx_returns_empty_for_edmx_with_no_associations() -> None:
    no_assoc = '<edmx:Edmx xmlns:edmx="http://schemas.microsoft.com/ado/2009/11/edmx"></edmx:Edmx>'
    src = _raw(no_assoc, source_type="edmx_file")
    result = EXTRACTOR.parse_edmx(src)

    assert result == []


def test_parse_edmx_preserves_entity_names_ending_in_s() -> None:
    """EDMX Role names are entity classes (singular) — must not be depluralized.

    Regression: 'Address' was being corrupted to 'Addres', so the implied FK
    never matched a real table and the synthetic FK was silently dropped.
    """
    src = _raw(EDMX_XML, source_type="edmx_file")
    result = EXTRACTOR.parse_edmx(src)

    all_tables = {r.from_table for r in result} | {r.to_table for r in result}
    assert "Address" in all_tables
    assert "Addres" not in all_tables


# ── parse_cs_linq ─────────────────────────────────────────────────────────────

def test_parse_cs_linq_extracts_include_chains() -> None:
    src = _raw(CS_LINQ, source_type="cs_file")
    shapes = EXTRACTOR.parse_cs_linq(src)

    assert len(shapes) >= 1
    roots = {s.root for s in shapes}
    assert "Patient" in roots


def test_parse_cs_linq_extracts_nested_then_include() -> None:
    src = _raw(CS_LINQ, source_type="cs_file")
    shapes = EXTRACTOR.parse_cs_linq(src)

    patient_shape = next((s for s in shapes if s.root == "Patient"), None)
    assert patient_shape is not None
    child_names = {c.table for c in patient_shape.children}
    assert "Prescription" in child_names

    prescription_child = next((c for c in patient_shape.children if c.table == "Prescription"), None)
    assert prescription_child is not None
    nested_names = {c.table for c in prescription_child.children}
    assert "PrescriptionDetail" in nested_names


def test_parse_cs_linq_associates_then_include_with_its_own_include() -> None:
    """Each ThenInclude must nest under its immediately preceding Include.

    Regression: all ThenIncludes were lumped under the first Include, so
    Customer -> Address was lost and Item received Address by mistake.
    """
    src = _raw(MULTI_INCLUDE_CS, source_type="cs_file")
    shapes = EXTRACTOR.parse_cs_linq(src)

    order_shape = next((s for s in shapes if s.root == "Order"), None)
    assert order_shape is not None

    by_table = {c.table: c for c in order_shape.children}
    assert "Item" in by_table
    assert "Customer" in by_table

    assert {c.table for c in by_table["Item"].children} == {"Product"}
    assert {c.table for c in by_table["Customer"].children} == {"Address"}


def test_parse_cs_linq_returns_empty_for_no_include() -> None:
    src = _raw("var x = _context.Patients.Where(p => p.Active).ToList();", source_type="cs_file")
    shapes = EXTRACTOR.parse_cs_linq(src)

    assert shapes == []


# ── parse_sql ─────────────────────────────────────────────────────────────────

def test_parse_sql_extracts_joins() -> None:
    src = _raw(SP_SQL)
    payload = EXTRACTOR.parse_sql(src)

    assert len(payload.joins) >= 1
    joined = {j.to_table.lower() for j in payload.joins}
    assert "patientaddress" in joined


def test_parse_sql_extracts_exact_match_filter() -> None:
    src = _raw(SP_SQL)
    payload = EXTRACTOR.parse_sql(src)

    exact = [f for f in payload.filters if f.pattern == "exact_match"]
    assert len(exact) >= 1
    fields = {f.field.lower() for f in exact}
    assert "statusid" in fields


def test_parse_sql_extracts_full_text_filter() -> None:
    src = _raw(SP_SQL)
    payload = EXTRACTOR.parse_sql(src)

    full_text = [f for f in payload.filters if f.pattern == "full_text"]
    assert len(full_text) >= 1


def test_parse_sql_extracts_range_filter() -> None:
    src = _raw(SP_SQL)
    payload = EXTRACTOR.parse_sql(src)

    range_filters = [f for f in payload.filters if f.pattern == "range"]
    assert len(range_filters) >= 1


def test_parse_sql_extracts_order_by() -> None:
    src = _raw(SP_SQL)
    payload = EXTRACTOR.parse_sql(src)

    assert len(payload.order_by) >= 1


def test_parse_sql_no_raw_text_in_payload() -> None:
    src = _raw("SELECT * FROM Patient WHERE ID = @ID -- secret comment", source_type="stored_proc")
    payload = EXTRACTOR.parse_sql(src)

    import dataclasses
    payload_str = str(dataclasses.asdict(payload))
    assert "secret comment" not in payload_str
    assert "SELECT" not in payload_str


def test_parse_sql_resolves_aliases_to_real_table_names() -> None:
    """Regression (H-1): JoinSignal/FilterSignal must store real table names, not aliases.

    `FROM Patient p JOIN PatientAddress a ON p.PatientID = a.PatientID` previously
    yielded from_table='p' / table='p', which never matched real schema tables, so
    synthetic FKs were dropped and field annotations never applied.
    """
    src = _raw(SP_SQL)
    payload = EXTRACTOR.parse_sql(src)

    # Join uses real table names on both sides, no bare aliases.
    join = payload.joins[0]
    assert {join.from_table, join.to_table} == {"Patient", "PatientAddress"}
    assert join.from_table not in {"p", "a"}

    # Filter/order signals carry the real table name, not the alias.
    assert all(f.table == "Patient" for f in payload.filters)
    assert all(s.table == "Patient" for s in payload.order_by)


def test_parse_sql_resolves_schema_qualified_alias() -> None:
    """Schema-qualified declarations resolve to 'schema.table'."""
    sql = "SELECT o.Total FROM dbo.Orders o WHERE o.StatusID = @s"
    payload = EXTRACTOR.parse_sql(_raw(sql))
    assert all(f.table == "dbo.Orders" for f in payload.filters)


def test_parse_sql_top1_sets_one_to_one_cardinality() -> None:
    sql = "SELECT TOP 1 p.ID FROM Patient p JOIN Address a ON p.ID = a.PatientID"
    src = _raw(sql)
    payload = EXTRACTOR.parse_sql(src)

    assert all(j.cardinality_hint == "one_to_one" for j in payload.joins)


# ── Story 11.1 — stop discarding the right join column ─────────────────────────

def test_parse_sql_carries_right_column() -> None:
    """The right-hand join column is no longer discarded (was `_right_col = m.group(5)`)."""
    payload = EXTRACTOR.parse_sql(_raw(SP_SQL))
    join = payload.joins[0]
    assert join.on_col == "PatientID"        # left column (back-compat field)
    assert join.right_on_col == "PatientID"  # right column — previously discarded
    assert join.raw_clause                   # verbatim clause captured for display
    assert join.source_object == "test_source"
    assert join.line_no is not None


def test_parse_sql_resolves_right_alias_to_table() -> None:
    """The right alias resolves to its real table, not the bare alias."""
    sql = "SELECT x.A FROM Orders o JOIN Customer c ON o.CustomerID = c.CustomerID"
    join = EXTRACTOR.parse_sql(_raw(sql)).joins[0]
    assert join.from_table == "Orders"
    assert join.to_table == "Customer"       # resolved from alias 'c', not 'c' itself
    assert join.on_col == "CustomerID"
    assert join.right_on_col == "CustomerID"


def test_parse_sql_self_join_distinct_left_right_tables() -> None:
    """A genuine self-join (same table, DIFFERENT columns) is carried, columns not collapsed."""
    sql = "SELECT e.Name FROM Employee e JOIN Employee m ON e.ManagerID = m.EmployeeID"
    payload = EXTRACTOR.parse_sql(_raw(sql))
    assert len(payload.joins) == 1
    join = payload.joins[0]
    assert join.from_table == "Employee"
    assert join.to_table == "Employee"
    assert join.on_col == "ManagerID"
    assert join.right_on_col == "EmployeeID"


def test_on_col_backcompat_property_returns_left() -> None:
    """`on_col` returns the left column; `left_on_col` mirrors it (zero-regression alias)."""
    j = JoinSignal(from_table="A", to_table="B", on_col="X", right_on_col="Y")
    assert j.on_col == "X"
    assert j.left_on_col == "X"
    assert j.right_on_col == "Y"


def test_parse_sql_multicolumn_on_sets_partial() -> None:
    """Multi-column ON (a.x=b.x AND a.y=b.y) is flagged partial — only the first eq is parsed."""
    sql = "SELECT o.Total FROM Orders o JOIN OrderLine l ON o.OrderID = l.OrderID AND o.Region = l.Region"
    join = EXTRACTOR.parse_sql(_raw(sql)).joins[0]
    assert join.partial is True


def test_parse_sql_expression_on_sets_partial() -> None:
    """An expression in the ON clause flags partial (validator must never report it 'valid')."""
    sql = "SELECT o.Total FROM Orders o JOIN Customer c ON o.CustomerID = c.CustomerID AND o.Code = UPPER(c.Code)"
    join = EXTRACTOR.parse_sql(_raw(sql)).joins[0]
    assert join.partial is True


def test_parse_sql_single_column_join_not_partial() -> None:
    """A plain single-column ON is NOT partial (guards against false positives)."""
    join = EXTRACTOR.parse_sql(_raw(SP_SQL)).joins[0]
    assert join.partial is False


def test_parse_sql_keeps_distinct_joins_between_same_table_pair() -> None:
    """Two relationships between the same table pair (e.g. ShipTo/BillTo → Address) must
    both be kept — deduping by table pair alone would hide a wrong-column join on all but
    the first, the exact failure Epic 11 catches. (H1)"""
    sql = (
        "SELECT o.Total FROM Orders o "
        "JOIN Address s ON o.ShipToAddressID = s.AddressID "
        "JOIN Address b ON o.BillToAddressID = b.AddressID"
    )
    payload = EXTRACTOR.parse_sql(_raw(sql))
    pairs = {(j.from_table, j.to_table, j.on_col, j.right_on_col) for j in payload.joins}
    assert ("Orders", "Address", "ShipToAddressID", "AddressID") in pairs
    assert ("Orders", "Address", "BillToAddressID", "AddressID") in pairs
    assert len(payload.joins) == 2


def test_parse_sql_matches_schema_qualified_join_target() -> None:
    """A schema-qualified JOIN target (`JOIN SalesLT.Product p`) must still parse — real
    SQL Server procs routinely schema-qualify. (M2)"""
    sql = (
        "SELECT * FROM SalesLT.SalesOrderDetail sod "
        "JOIN SalesLT.Product p ON sod.ProductID = p.ProductModelID"
    )
    payload = EXTRACTOR.parse_sql(_raw(sql))
    assert len(payload.joins) == 1
    join = payload.joins[0]
    assert join.from_table == "SalesLT.SalesOrderDetail"
    assert join.to_table == "SalesLT.Product"
    assert join.on_col == "ProductID"
    assert join.right_on_col == "ProductModelID"


# ── parse_sql: cs_file inline-SQL scan-completeness ────────────────────────────
# Spec: spec-code-insight-scan-completeness.md. Re-implementation after a first
# attempt was reverted for a whole-file gate bug (a call-site literal anywhere in
# the file silently suppressed fallback detection for unrelated bare literals
# elsewhere). Every classification below must be made per-literal, independently.

def test_cs_line_commented_join_not_detected_but_unrelated_sql_elsewhere_still_parses() -> None:
    """I/O matrix row 1 (// comment) + AC1: comment suppressed, unrelated SQL parses."""
    cs = (
        "public class Foo {\n"
        "    void Bar() {\n"
        "        // var sql = \"SELECT * FROM A JOIN B ON a.Id = b.AId\";\n"
        "        var real = \"SELECT * FROM C JOIN D ON c.Id = d.CId\";\n"
        "    }\n"
        "}\n"
    )
    payload = EXTRACTOR.parse_sql(_raw(cs, source_type="cs_file"))
    joined = {j.to_table.lower() for j in payload.joins}
    assert "d" in joined
    assert "b" not in joined


def test_cs_block_commented_join_not_detected_but_unrelated_sql_elsewhere_still_parses() -> None:
    """I/O matrix row 1 (/* */ comment), distinct from the // test above."""
    cs = (
        "public class Foo {\n"
        "    /* var sql = \"SELECT * FROM A JOIN B ON a.Id = b.AId\"; */\n"
        "    void Bar() {\n"
        "        var real = \"SELECT * FROM C JOIN D ON c.Id = d.CId\";\n"
        "    }\n"
        "}\n"
    )
    payload = EXTRACTOR.parse_sql(_raw(cs, source_type="cs_file"))
    joined = {j.to_table.lower() for j in payload.joins}
    assert "d" in joined
    assert "b" not in joined


def test_cs_literal_with_url_slashes_preserved_and_unrelated_sql_parses() -> None:
    """I/O matrix row 2: a literal containing '//' is not mistaken for a comment, and
    doesn't swallow the rest of the file as commented-out."""
    cs = (
        "public class Foo {\n"
        "    void Bar() {\n"
        "        var url = \"http://example.com/api\";\n"
        "        var sql = \"SELECT * FROM A JOIN B ON a.Id = b.AId\";\n"
        "    }\n"
        "}\n"
    )
    payload = EXTRACTOR.parse_sql(_raw(cs, source_type="cs_file"))
    joined = {j.to_table.lower() for j in payload.joins}
    assert "b" in joined


def test_cs_call_site_literal_join_detected() -> None:
    """I/O matrix row 3: Dapper .Query<T>(...) call site with a literal JOIN."""
    cs = (
        "public class Repo {\n"
        "    public void Get() {\n"
        "        var rows = conn.Query<Foo>(\"SELECT * FROM A JOIN B ON a.Id = b.AId\");\n"
        "    }\n"
        "}\n"
    )
    payload = EXTRACTOR.parse_sql(_raw(cs, source_type="cs_file"))
    joined = {j.to_table.lower() for j in payload.joins}
    assert "b" in joined


def test_cs_sqlcommand_and_commandtext_call_sites_detected() -> None:
    """I/O matrix row 3, other recognized markers: SqlCommand( and CommandText =."""
    cs = (
        "public class Repo {\n"
        "    public void Get() {\n"
        "        var cmd = new SqlCommand(\"SELECT * FROM A JOIN B ON a.Id = b.AId\", conn);\n"
        "    }\n"
        "    public void Get2() {\n"
        "        var cmd2 = new SqlCommand();\n"
        "        cmd2.CommandText = \"SELECT * FROM C JOIN D ON c.Id = d.CId\";\n"
        "    }\n"
        "}\n"
    )
    payload = EXTRACTOR.parse_sql(_raw(cs, source_type="cs_file"))
    joined = {j.to_table.lower() for j in payload.joins}
    assert "b" in joined
    assert "d" in joined


def test_cs_fromsqlraw_and_fromsqlinterpolated_call_sites_detected() -> None:
    """I/O matrix row 3, EF Core markers: .FromSqlRaw( and .FromSqlInterpolated(."""
    cs = (
        "public class Repo {\n"
        "    public void Get() {\n"
        "        var a = ctx.Set<Foo>().FromSqlRaw(\"SELECT * FROM A JOIN B ON a.Id = b.AId\");\n"
        "    }\n"
        "    public void Get2(string id) {\n"
        "        var b = ctx.Set<Foo>().FromSqlInterpolated(\n"
        "            $\"SELECT * FROM C JOIN D ON c.Id = d.CId WHERE c.Id={id}\");\n"
        "    }\n"
        "}\n"
    )
    payload = EXTRACTOR.parse_sql(_raw(cs, source_type="cs_file"))
    joined = {j.to_table.lower() for j in payload.joins}
    assert "b" in joined
    assert "d" in joined


def test_cs_interpolated_placeholder_unwrapped_for_filter() -> None:
    """I/O matrix row 4: {tbl} unwraps to 'tbl' and is usable as the table token."""
    cs = (
        "public class Repo {\n"
        "    public void Get(string tbl) {\n"
        "        var rows = conn.Query<Foo>($\"SELECT * FROM {tbl} p WHERE p.Id=@id\");\n"
        "    }\n"
        "}\n"
    )
    payload = EXTRACTOR.parse_sql(_raw(cs, source_type="cs_file"))
    assert any(f.table.lower() == "tbl" for f in payload.filters)


def test_cs_escaped_braces_collapsed_before_hole_unwrapping() -> None:
    """An escaped `{{`/`}}` next to a real `{expr}` hole must not corrupt the hole."""
    cs = (
        "public class Repo {\n"
        "    public void Get(string tbl) {\n"
        "        var rows = conn.Query<Foo>($\"SELECT * FROM {tbl} p {{literal}} WHERE p.Id=@id\");\n"
        "    }\n"
        "}\n"
    )
    payload = EXTRACTOR.parse_sql(_raw(cs, source_type="cs_file"))
    assert any(f.table.lower() == "tbl" for f in payload.filters)


def test_cs_call_site_concatenated_literals_joined_across_boundary() -> None:
    """I/O matrix row 5: a JOIN spanning a `+`-concatenation boundary is detected."""
    cs = (
        "public class Repo {\n"
        "    public void Get() {\n"
        "        var rows = conn.Query<Foo>(\"SELECT * FROM A \" +\n"
        "            \"JOIN B ON a.Id = b.AId\");\n"
        "    }\n"
        "}\n"
    )
    payload = EXTRACTOR.parse_sql(_raw(cs, source_type="cs_file"))
    joined = {j.to_table.lower() for j in payload.joins}
    assert "b" in joined


def test_cs_bare_literal_fallback_detected_without_call_site() -> None:
    """I/O matrix row 6: a bare literal never passed to a recognized API still parses."""
    cs = (
        "public class Repo {\n"
        "    public void Get() {\n"
        "        string sql = \"SELECT * FROM A JOIN B ON a.Id = b.AId\";\n"
        "        Log(sql);\n"
        "    }\n"
        "}\n"
    )
    payload = EXTRACTOR.parse_sql(_raw(cs, source_type="cs_file"))
    joined = {j.to_table.lower() for j in payload.joins}
    assert "b" in joined


def test_cs_mixed_call_site_and_bare_literal_both_detected() -> None:
    """I/O matrix row 7 / AC6 — THE regression fix under test.

    The previous (reverted) implementation computed the fallback decision once for
    the whole file: a single recognized call site anywhere in the .cs file silently
    disabled fallback detection for every other, unrelated bare literal in that same
    file. The corrected design decides per literal, independently, so neither
    literal's classification may suppress the other.
    """
    cs = (
        "public class Repo {\n"
        "    public void Get() {\n"
        "        var rows = conn.Query<Foo>(\"SELECT * FROM A JOIN B ON a.Id = b.AId\");\n"
        "    }\n"
        "    public void Get2() {\n"
        "        string sql2 = \"SELECT * FROM C JOIN D ON c.Id = d.CId\";\n"
        "        Log(sql2);\n"
        "    }\n"
        "}\n"
    )
    payload = EXTRACTOR.parse_sql(_raw(cs, source_type="cs_file"))
    joined = {j.to_table.lower() for j in payload.joins}
    assert "b" in joined, "call-site literal's JOIN must be detected"
    assert "d" in joined, "unrelated bare literal's JOIN must NOT be suppressed by the call site"


def test_cs_bare_literal_order_by_only_detected_via_fallback() -> None:
    """I/O matrix row 8: a bare literal containing only ORDER BY is not dropped."""
    cs = (
        "public class Repo {\n"
        "    public void Get() {\n"
        "        string s = \"ORDER BY Patient.LastName\";\n"
        "        Log(s);\n"
        "    }\n"
        "}\n"
    )
    payload = EXTRACTOR.parse_sql(_raw(cs, source_type="cs_file"))
    assert len(payload.order_by) >= 1
    assert payload.order_by[0].field.lower() == "lastname"


def test_cs_bare_literal_group_by_only_detected_via_fallback() -> None:
    """I/O matrix row 8, GROUP BY variant: also must not be dropped."""
    cs = (
        "public class Repo {\n"
        "    public void Get() {\n"
        "        string s = \"GROUP BY Patient.StatusID\";\n"
        "        Log(s);\n"
        "    }\n"
        "}\n"
    )
    payload = EXTRACTOR.parse_sql(_raw(cs, source_type="cs_file"))
    assert len(payload.group_by) >= 1


def test_cs_multiline_call_site_literal_argument_detected() -> None:
    """Explicitly required: the literal argument sits on its own line, separate from
    the call-site marker's line."""
    cs = (
        "public class Repo {\n"
        "    public void Get() {\n"
        "        var rows = conn.Query<Foo>(\n"
        "            \"SELECT * FROM A JOIN B ON a.Id = b.AId\"\n"
        "        );\n"
        "    }\n"
        "}\n"
    )
    payload = EXTRACTOR.parse_sql(_raw(cs, source_type="cs_file"))
    joined = {j.to_table.lower() for j in payload.joins}
    assert "b" in joined


def test_cs_join_signal_line_no_matches_original_source_line() -> None:
    """AC7: JoinSignal.line_no for a cs_file source must reference the position in the
    ORIGINAL raw.text, not the synthetic scan blob assembled for scanning."""
    cs = (
        "using System;\n"                                                            # 1
        "\n"                                                                         # 2
        "public class Repo {\n"                                                      # 3
        "    public void Get() {\n"                                                  # 4
        "        var unrelated = \"just some text, not sql\";\n"                     # 5
        "        var rows = conn.Query<Foo>(\"SELECT * FROM A JOIN B ON a.Id = b.AId\");\n"  # 6
        "    }\n"                                                                    # 7
        "}\n"                                                                        # 8
    )
    payload = EXTRACTOR.parse_sql(_raw(cs, source_type="cs_file"))
    join = next(j for j in payload.joins if j.to_table.lower() == "b")
    assert join.line_no == 6


def test_stored_proc_scanning_bypasses_cs_literal_pipeline() -> None:
    """Boundaries & Constraints: stored_proc/edmx_file sources keep scanning raw.text
    directly — the new cs_file literal-extraction pipeline must never run for them.
    Plain T-SQL has no quoted C# string literals, so if the pipeline were mistakenly
    applied here it would extract zero literals, build an empty scan blob, and lose
    every join. Finding the join proves raw.text was scanned directly, unchanged."""
    sql = "SELECT p.PatientID FROM Patient p JOIN PatientAddress a ON p.PatientID = a.PatientID"
    payload = EXTRACTOR.parse_sql(_raw(sql, source_type="stored_proc"))
    assert payload.joins
    assert payload.joins[0].to_table.lower() == "patientaddress"


# ── detect_obsolescence ───────────────────────────────────────────────────────

@pytest.mark.parametrize("marker", [
    "[Obsolete]",
    "[Obsolete(",
    "// OBSOLETE",
    "// DEPRECATED",
    "// TODO: remove",
    "// TODO: delete",
    "#region LEGACY",
])
def test_detect_obsolescence_recognises_markers(marker: str) -> None:
    src = _raw(f"public class Foo {{\n  {marker}\n  public void Bar() {{}}\n}}", source_type="cs_file")
    assert EXTRACTOR.detect_obsolescence(src) is True


def test_detect_obsolescence_clean_source_returns_false() -> None:
    src = _raw("public class Foo { public void Bar() {} }", source_type="cs_file")
    assert EXTRACTOR.detect_obsolescence(src) is False


# ── detect_dynamic_sql ────────────────────────────────────────────────────────

@pytest.mark.parametrize("snippet", [
    "EXEC (@sql)",
    "sp_executesql @stmt",
    "string sql = \"SELECT\"",
    "var sb = new StringBuilder();",
])
def test_detect_dynamic_sql_recognises_patterns(snippet: str) -> None:
    src = _raw(snippet, source_type="stored_proc")
    assert EXTRACTOR.detect_dynamic_sql(src) is True


def test_detect_dynamic_sql_static_sql_returns_false() -> None:
    src = _raw(SP_SQL)
    assert EXTRACTOR.detect_dynamic_sql(src) is False


# ── document_shapes_to_hints ──────────────────────────────────────────────────

def test_document_shapes_to_hints_flattens_tree() -> None:
    shape = DocumentShape(
        root="Patient",
        children=[
            Child(
                table="Prescription",
                cardinality="one_to_many",
                children=[Child(table="PrescriptionDetail", cardinality="one_to_many")],
            ),
            Child(table="Address", cardinality="one_to_one"),
        ],
    )
    hints = document_shapes_to_hints([shape])

    assert len(hints) == 3
    parent_child = {(h.parent_table, h.child_table): h for h in hints}
    assert ("Patient", "Prescription") in parent_child
    assert ("Prescription", "PrescriptionDetail") in parent_child
    assert ("Patient", "Address") in parent_child


def test_document_shapes_to_hints_depth_values() -> None:
    shape = DocumentShape(
        root="Patient",
        children=[
            Child(
                table="Prescription",
                cardinality="one_to_many",
                children=[Child(table="PrescriptionDetail", cardinality="one_to_many")],
            ),
        ],
    )
    hints = document_shapes_to_hints([shape])
    by_child = {h.child_table: h for h in hints}

    assert by_child["Prescription"].depth == 1
    assert by_child["PrescriptionDetail"].depth == 2


def test_document_shapes_to_hints_source_is_linq_include() -> None:
    shape = DocumentShape(root="A", children=[Child(table="B", cardinality="one_to_many")])
    hints = document_shapes_to_hints([shape])

    assert all(h.source == "linq_include" for h in hints)


def test_document_shapes_to_hints_empty_input() -> None:
    assert document_shapes_to_hints([]) == []


# ── extract_all integration ───────────────────────────────────────────────────

def test_extract_all_processes_multiple_source_types() -> None:
    sources = [
        RawSource(name="entities.edmx", source_type="edmx_file",
                  text=EDMX_XML, modified_at=time.time() - 3600),
        RawSource(name="SP_GetPatient", source_type="stored_proc",
                  text=SP_SQL, modified_at=time.time() - 3600),
        RawSource(name="PatientService.cs", source_type="cs_file",
                  text=CS_LINQ, modified_at=time.time() - 3600),
    ]
    payloads, shapes = EXTRACTOR.extract_all(sources)

    assert len(payloads) >= 1
    assert len(shapes) >= 1


def test_extract_all_skips_signal_free_stored_proc() -> None:
    """SPs with no JOIN/filter signals (utility/DDL/logging) are not emitted —
    they add nothing for the LLM but inflate batch token counts."""
    sources = [
        RawSource(name="SP_Noop", source_type="stored_proc",
                  text="SET NOCOUNT ON;\nPRINT 'maintenance';", modified_at=time.time()),
    ]
    payloads, _shapes = EXTRACTOR.extract_all(sources)

    assert payloads == []


def test_extract_all_skips_broken_source_gracefully() -> None:
    sources = [
        RawSource(name="bad.edmx", source_type="edmx_file",
                  text="<not xml <<<", modified_at=time.time()),
        RawSource(name="SP_Good", source_type="stored_proc",
                  text=SP_SQL, modified_at=time.time()),
    ]
    payloads, shapes = EXTRACTOR.extract_all(sources)

    # Good SP still produces a payload
    assert any(p.source_name == "SP_Good" for p in payloads)
