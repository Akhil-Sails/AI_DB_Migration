from app.models.schemas import ColumnMetadata, TableMetadata
from app.services.pg.copy_rows import clean, load_order, select_expr


def tbl(name, *fks):
    cols = [ColumnMetadata(name="id", data_type="int", nullable=False, is_primary_key=True, is_foreign_key=False)]
    cols += [ColumnMetadata(name=f"{f}_id", data_type="int", nullable=True, is_primary_key=False,
                            is_foreign_key=True, references_table=f, references_column="id") for f in fks]
    return TableMetadata(name=name, estimated_row_count=0, columns=cols, indexes=[])


def test_load_order_parents_first():
    tables = [tbl("c", "b"), tbl("b", "a"), tbl("a")]
    assert load_order(tables, {"a", "b", "c"}) == ["a", "b", "c"]


def test_load_order_self_reference_and_cycle_do_not_hang():
    assert load_order([tbl("a", "a")], {"a"}) == ["a"]
    assert sorted(load_order([tbl("a", "b"), tbl("b", "a")], {"a", "b"})) == ["a", "b"]


def test_load_order_ignores_excluded_parents():
    assert load_order([tbl("b", "a")], {"b"}) == ["b"]


def test_select_expr_converts_types_pyodbc_cannot_fetch():
    assert select_expr("Loc", "geography") == "[Loc].STAsText() AS [Loc]"
    assert select_expr("At", "datetimeoffset(7)") == "CONVERT(varchar(40), [At], 127) AS [At]"
    assert select_expr("Name", "varchar(50)") == "[Name]"
    assert select_expr("we]ird", "int") == "[we]]ird]"


def test_clean_strips_nul_only_from_strings():
    assert clean("a\x00b") == "ab"
    assert clean(b"a\x00b") == b"a\x00b"
    assert clean(None) is None
