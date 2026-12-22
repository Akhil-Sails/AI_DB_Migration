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


def test_converted_pairs_do_not_block_approval_but_real_losses_do():
    from app.services.pg.mapping import ColumnMapping, TableMapping, PgMapping
    from app.services.pg.type_map import compare_types

    level, why = compare_types("int", "boolean")
    assert level == "lossy"
    m = PgMapping(destination_schema_exists=True, source_columns={}, dest_columns={}, tables=[
        TableMapping(source="a", dest="a", status="approved", columns=[ColumnMapping(source="x", dest="x", type_level=level, issues=[why])]),
        TableMapping(source="b", dest="b", status="approved", columns=[ColumnMapping(source="y", dest="y", type_level="lossy", issues=["destination numeric precision or scale is smaller than source"])]),
    ])
    assert list(m.issues()) == ["b"]


def test_graph_keeps_code_insight_for_postgresql_only_with_a_repository(monkeypatch):
    from langgraph.graph import END

    from app.agents import graph
    from app.models.schemas import CodeInsightConfig
    from app.services import connection_config

    pg = {"target_engine": "postgresql"}
    monkeypatch.setattr(connection_config, "get_code_insight_config", lambda: CodeInsightConfig(repo_path="https://git/x"))
    assert graph._route_after_analyze(pg) == "code_insight"
    assert graph._route_after_code_insight({**pg, "current_stage": "CODE_INSIGHT"}) == "code_insight"
    assert graph._route_after_code_insight({**pg, "current_stage": "CODE_INSIGHT_REVIEWED"}) == END
    monkeypatch.setattr(connection_config, "get_code_insight_config", lambda: CodeInsightConfig(repo_path=" "))
    assert graph._route_after_analyze(pg) == END


def test_naming_conventions_for_generated_names():
    from app.services.pg.ddl import generate_ddl
    from app.services.pg.type_map import to_name

    assert [to_name("dbo.iVerifyCase", c) for c in ("snake", "camel", "pascal", "keep")] == [
        "i_verify_case", "iVerifyCase", "IVerifyCase", "iVerifyCase"]
    assert to_name("TATReport", "camel") == "tatReport" and to_name("last name", "pascal") == "LastName"
    t = table("dbo.OrderItem", col("OrderId", "int", False, True), col("UnitPrice", "decimal(9,2)"))
    ddl = generate_ddl([t], "public", naming="camel")
    assert '"orderItem"' in ddl and '"OrderId"' in ddl and '"UnitPrice"' in ddl  # tables follow the naming, columns keep the source spelling
    assert '"order_item"' in generate_ddl([t])  # default unchanged


async def test_generated_mapping_uses_the_chosen_naming():
    m = await propose_mapping(SRC, [], naming="pascal")
    t = next(x for x in m.tables if x.source == "dbo.Customers")
    assert t.dest == "Customers" and [c.dest for c in t.columns] == ["CustomerId", "FullName", "Phone"]


async def test_naming_endpoint_saves_and_drops_a_generated_proposal(tmp_path, monkeypatch):
    import json

    from app.api.routes import pg_migration as r
    from app.services.pg import config, mapping_store

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(config, "_PATH", tmp_path / "pg_config.json")
    monkeypatch.setattr(mapping_store, "_PATH", tmp_path / "pg_mapping.json")
    monkeypatch.setattr(mapping_store, "_PROGRESS", tmp_path / "pg_progress.json")
    monkeypatch.setattr(r.project_config, "active_id", lambda: None)
    monkeypatch.setattr(r.schema_reader, "read_destination", lambda _cfg: [])
    mapping_store.save_mapping(await propose_mapping(SRC, []))
    mapping_store.mark("proposed", "k")
    mapping_store.mark("compared", "k")
    out = await r.put_naming(r.NamingRequest(naming="camel"))
    assert json.loads(out.body)["data"] == {"naming": "camel", "reset": True}
    assert config.get_pg_config().naming == "camel"
    assert mapping_store.load_mapping() is None and mapping_store.milestones() == {"compared": "k"}
    monkeypatch.setattr(r.schema_reader, "read_destination", lambda _cfg: DST)
    assert (await r.put_naming(r.NamingRequest(naming="pascal"))).status_code == 409


async def test_a_mapping_is_only_visible_for_the_destination_it_was_proposed_for(tmp_path, monkeypatch):
    from app.services.pg import mapping_store
    from app.services.pg.config import PgConfig

    monkeypatch.setattr(mapping_store, "_PATH", tmp_path / "pg_mapping.json")
    monkeypatch.setattr(mapping_store, "_PROGRESS", tmp_path / "pg_progress.json")
    a, b = PgConfig(host="h", database="a"), PgConfig(host="h", database="b")
    monkeypatch.setattr("app.services.pg.config.get_pg_config", lambda: a)
    mapping_store.save_mapping(await propose_mapping(SRC, DST))
    mapping_store.mark("proposed", a.key)
    assert mapping_store.load_mapping() is not None
    monkeypatch.setattr("app.services.pg.config.get_pg_config", lambda: b)
    assert mapping_store.load_mapping() is None  # a new migration starts without the old tables and approvals
