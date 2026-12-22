import pytest

from app.models.schemas import ColumnMetadata, TableMetadata
from app.services.pg.mapping import apply_edit, approve_where, pair_tables, propose_mapping


def col(name, dtype, nullable=True, pk=False):
    return ColumnMetadata(name=name, data_type=dtype, nullable=nullable, is_primary_key=pk, is_foreign_key=False)


def table(name, *cols):
    return TableMetadata(name=name, estimated_row_count=0, columns=list(cols), indexes=[])


SRC = [
    table("dbo.Customers", col("CustomerId", "int", False, True), col("FullName", "varchar(120)", False), col("Phone", "varchar(20)")),
    table("dbo.iVerifyCase", col("CaseId", "int", False, True)),
    table("dbo.Staff", col("StaffId", "int", False, True), col("Surname", "varchar(50)")),
    table("dbo.Customers_old", col("Id", "int")),
]
DST = [
    table("customers", col("customer_id", "integer", False, True), col("full_name", "character varying(120)", False),
          col("telephone", "character varying(20)"), col("tenant_id", "uuid", False)),
    table("i_verify_case", col("case_id", "integer", False, True)),
    table("employees", col("staff_id", "integer", False, True), col("last_name", "character varying(50)")),
]


def test_pairing_exact_and_snake():
    p = pair_tables(SRC, DST)
    assert p["dbo.Customers"] == ("customers", "exact") and p["dbo.iVerifyCase"] == ("i_verify_case", "exact")
    assert "dbo.Staff" not in p  # nothing close enough by name


async def test_deterministic_only():
    m = await propose_mapping(SRC, DST)
    by = {t.source: t for t in m.tables}
    assert by["dbo.Staff"].status == "unmapped" and by["dbo.Customers"].status == "proposed"
    cols = {c.source: c for c in by["dbo.Customers"].columns}
    assert cols["FullName"].confidence == "exact" and cols["Phone"].dest is None
    assert by["dbo.Customers"].dest_required_unmapped == []  # NOT NULL, nothing feeds it: the copy fills it with a stand-in
    assert by["dbo.Customers_old"].looks_like_backup


async def test_llm_suggestions_are_validated():
    async def tables(unmatched, free):
        return {"dbo.Staff": ("employees", "staff are employees"), "dbo.Customers_old": ("does_not_exist", "made up"),
                "dbo.Nope": ("customers", "unknown source")}

    async def columns(gaps):
        return {"dbo.Customers": {"Phone": "telephone"}, "dbo.Staff": {"Surname": "tenant_id"}, "dbo.Ghost": {"X": "y"}}

    m = await propose_mapping(SRC, DST, suggest_tables=tables, suggest_columns=columns)
    by = {t.source: t for t in m.tables}
    assert (by["dbo.Staff"].dest, by["dbo.Staff"].confidence) == ("employees", "llm")
    assert by["dbo.Customers_old"].dest is None  # hallucinated destination dropped
    phone = next(c for c in by["dbo.Customers"].columns if c.source == "Phone")
    assert (phone.dest, phone.confidence) == ("telephone", "llm")
    surname = next(c for c in by["dbo.Staff"].columns if c.source == "Surname")
    assert surname.dest is None  # 'tenant_id' is not a free column of employees (it only exists on customers)


async def test_generated_mode_when_no_destination():
    m = await propose_mapping(SRC, [])
    assert not m.destination_schema_exists
    assert {t.dest for t in m.tables} >= {"customers", "i_verify_case"} and all(t.confidence == "generated" for t in m.tables)


async def test_edit_approve_and_survive_repropose():
    m = await propose_mapping(SRC, DST)
    with pytest.raises(ValueError):
        apply_edit(m, "dbo.Staff", status="approved")  # no destination yet
    with pytest.raises(ValueError):
        apply_edit(m, "dbo.Staff", dest="nope")
    t = apply_edit(m, "dbo.Staff", dest="employees")
    assert t.confidence == "manual" and t.status == "proposed" and t.columns[0].dest == "staff_id"
    apply_edit(m, "dbo.Staff", columns={"Surname": "last_name"}, status="approved")
    apply_edit(m, "dbo.Customers_old", status="excluded")
    again = await propose_mapping(SRC, DST, previous=m)
    by = {x.source: x for x in again.tables}
    assert by["dbo.Staff"].status == "approved" and by["dbo.Staff"].dest == "employees"
    assert by["dbo.Customers_old"].status == "excluded"


async def test_bulk_approve_skips_risky_tables():
    m = await propose_mapping(SRC, DST)
    n = approve_where(m, {"exact"})
    by = {t.source: t.status for t in m.tables}
    assert by["dbo.iVerifyCase"] == "approved"        # clean
    assert by["dbo.Customers"] == "proposed"           # Phone unmapped and tenant_id unfed
    assert n == 1


async def test_seed_legacy_pairs_only_when_keys_exist():
    from app.services.pg.mapping import seed_legacy

    src = [table("dbo.Company", col("UidCompany", "int", False, True), col("CoName", "varchar(50)")), table("dbo.Other", col("Id", "int"))]
    dst = [table("client", col("id", "uuid", False, True), col("legacy_uid_company", "character varying(128)"), col("co_name", "character varying(50)"))]
    m = await propose_mapping(src, dst)
    pairs = [{"source": "dbo.Company", "dest": "client", "source_key": "UidCompany", "dest_key": "legacy_uid_company"},
             {"source": "dbo.Other", "dest": "client", "source_key": "Nope", "dest_key": "legacy_uid_company"}]
    res = seed_legacy(m, pairs)
    assert [r["applied"] for r in res] == [True, False]
    t = next(x for x in m.tables if x.source == "dbo.Company")
    assert (t.dest, t.confidence, t.status) == ("client", "legacy", "proposed")
    key = next(c for c in t.columns if c.source == "UidCompany")
    assert key.dest == "legacy_uid_company"


async def test_crosswalk_roundtrip():
    from app.services.pg.mapping import export_crosswalk, import_crosswalk

    m = await propose_mapping(SRC, DST)
    text = export_crosswalk(m)
    assert text.splitlines()[0].startswith("source_table,") and "dbo.Staff" in text
    assert "customers (" in next(line for line in text.splitlines() if line.startswith("dbo.Customers_old"))  # suggested, not applied
    csv_in = "source_table,dest_table,decision\ndbo.Staff,employees,approve\ndbo.Customers_old,,exclude\ndbo.Ghost,x,approve\ndbo.iVerifyCase,nope,approve\n"
    res = import_crosswalk(m, csv_in)
    by = {r["source"]: r["ok"] for r in res}
    assert by == {"dbo.Staff": True, "dbo.Customers_old": True, "dbo.Ghost": False, "dbo.iVerifyCase": False}
    st = {t.source: t.status for t in m.tables}
    assert st["dbo.Staff"] == "approved" and st["dbo.Customers_old"] == "excluded"


# ── review patches (BMAD code review, second pass) ────────────────────────

async def test_fingerprint_changes_when_a_column_is_remapped():
    m = await propose_mapping(SRC, DST)
    before = m.fingerprint()
    t = next(x for x in m.tables if x.source == "dbo.Customers")
    next(c for c in t.columns if c.source == "FullName").dest = None
    assert m.fingerprint() != before


async def test_bulk_approve_skips_excluded_tables():
    from app.services.pg.mapping import apply_bulk

    m = await propose_mapping(SRC, DST)
    t = next(x for x in m.tables if x.source == "dbo.Customers")
    t.status = "excluded"
    out = apply_bulk(m, ["dbo.Customers"], "approve")
    assert out["applied"] == 0 and out["skipped"][0]["reason"].startswith("excluded")
    assert t.status == "excluded"


def test_unmapped_required_foreign_key_is_listed_even_with_a_standin_type():
    from app.services.pg.mapping import _unfillable

    cols = {"company_id": {"type": "uuid", "nullable": False, "has_default": False, "fk": True},
            "note": {"type": "text", "nullable": False, "has_default": False, "fk": False}}
    assert _unfillable(cols, set()) == ["company_id"]  # the plain text column gets a stand-in at copy time
    assert _unfillable(cols, {"company_id"}) == []


def test_batches_and_dest_text_stay_inside_their_budgets():
    from app.services.pg import mapping_llm as ml

    assert [len(b) for b in ml._batches(["a", "b", "c"], lambda _: 0)] == [3]  # a zero size still counts
    many = [table(f"t{i}", col("c", "int")) for i in range(5000)]
    assert len(ml._dest_text(many)) <= ml._DEST_BUDGET


def test_milestones_survive_a_corrupt_progress_file(tmp_path, monkeypatch):
    from app.services.pg import mapping_store as ms

    f = tmp_path / "pg_progress.json"
    f.write_text("{not json", encoding="utf-8")
    monkeypatch.setattr(ms, "_PROGRESS", f)
    assert ms.milestones() == {}
    ms.mark("approved", "x")
    assert ms.milestones() == {"approved": "x"}
