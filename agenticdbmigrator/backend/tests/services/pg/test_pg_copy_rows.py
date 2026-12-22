from app.models.schemas import ColumnMetadata, TableMetadata
from app.services.pg.copy_rows import clean, load_order, select_expr
from app.services.pg.schema_reader import PgColumn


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


def test_llm_batches_respect_size_budget():
    from app.services.pg import mapping_llm as m

    items = ["x" * 2000] * 7 + ["y" * 20000]
    out = m._batches(items, len)
    assert all(sum(map(len, b)) <= m._BATCH_BUDGET or len(b) == 1 for b in out)
    assert sum(len(b) for b in out) == len(items)


def test_llm_dest_text_shrinks_to_budget():
    from app.services.pg import mapping_llm as m

    free = [tbl(f"dest_table_{i}", *[f"parent{j}" for j in range(15)]) for i in range(120)]
    assert len(m._dest_text(free)) <= m._DEST_BUDGET


def test_to_snake_collapses_underscores_and_stays_unique_under_63():
    from app.services.pg.type_map import to_snake

    assert to_snake("Doc_Bureau_Of_Industry") == "doc_bureau_of_industry"
    assert to_snake("dbo.iVerifyCase") == "i_verify_case"
    base = "Doc_Bureau_Of_Industry_Security_Denied_Persons_Extra_Name_Of_The_Long_Column_"
    a, b = to_snake(base + "One"), to_snake(base + "Two")
    assert len(a) <= 63 and len(b) <= 63 and a != b
    assert to_snake(base + "One") == a  # deterministic: mapping and DDL must agree


def test_bulk_approve_exclude_include():
    from app.services.pg.mapping import PgMapping, TableMapping, apply_bulk

    m = PgMapping(destination_schema_exists=True, source_columns={}, dest_columns={}, tables=[
        TableMapping(source="a", dest="a", status="proposed"),
        TableMapping(source="b", dest=None, status="unmapped"),
    ])
    r = apply_bulk(m, ["a", "b", "zz"], "approve")
    assert r["applied"] == 1 and [s["source"] for s in r["skipped"]] == ["b", "zz"]
    assert m.tables[0].status == "approved"
    assert apply_bulk(m, ["a", "b"], "exclude")["applied"] == 2
    assert apply_bulk(m, ["a", "b"], "include")["applied"] == 2
    assert [t.status for t in m.tables] == ["proposed", "unmapped"]


def test_required_unmapped_ignores_columns_that_fill_themselves():
    from app.services.pg.mapping import ColumnMapping, finish_columns

    src = tbl("s")
    dest = TableMetadata(name="d", estimated_row_count=0, indexes=[], columns=[
        PgColumn(name="id", data_type="integer", nullable=False, is_primary_key=True, is_foreign_key=False, has_default=True),
        ColumnMetadata(name="code", data_type="tsvector", nullable=False, is_primary_key=False, is_foreign_key=False),
    ])
    _cols, required = finish_columns([ColumnMapping(source="id")], src, dest)
    assert required == ["code"]  # id has a default; code has none and no type stand-in exists


def test_fallback_gives_a_stand_in_per_pg_type_and_none_for_unknown():
    from app.services.pg.copy_rows import fallback

    assert fallback("text")[0]() == "" and fallback("character varying(32)")[0]() == ""
    assert fallback("boolean")[0]() is False and fallback("bigint")[0]() == 0 and fallback("numeric(10, 2)")[0]() == 0
    assert len(str(fallback("uuid")[0]())) == 36 and fallback("timestamp with time zone")[0]().tzinfo
    assert fallback("tsvector") is None and fallback("text[]") is None and fallback("ARRAY") is None


def test_fixer_converts_or_nulls_and_cuts_and_derives():
    from app.services.pg.copy_rows import _fixer, derive_uuid

    seen = []
    note = lambda used, why: seen.append(why)  # noqa: E731
    b = _fixer("boolean", "int", None, note)
    assert (b(0), b(1), b(None), b(2)) == (False, True, None, None)
    assert _fixer("boolean", "char(1)", None, note)("Y") is True
    d = _fixer("date", "nvarchar(15)", None, note)
    assert str(d("2024-01-05")) == "2024-01-05" and str(d("20240106")) == "2024-01-06" and d("junk") is None
    assert _fixer("character varying(3)", "varchar(50)", None, note)("abcdef") == "abc"
    u = _fixer("uuid", "int", "case", note)
    assert u(5) == derive_uuid("case", 5) != derive_uuid("case", 6) and u(None) is None
    assert _fixer("integer", "int", None, note) is None and len(seen) == 3



def test_interval_is_not_given_an_integer_standin():
    from app.services.pg.copy_rows import fallback

    assert fallback("interval") is None
    assert fallback("integer") is not None and fallback("bigint") is not None
