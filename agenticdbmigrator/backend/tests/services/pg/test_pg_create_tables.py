from app.models.schemas import ColumnMetadata, TableMetadata
from app.services.pg.config import PgConfig
from app.services.pg.create_tables import create_missing_tables
from app.services.pg.mapping import approve_where, propose_mapping

CFG = PgConfig(host="h", database="d")


def col(name, dtype, nullable=True, pk=False):
    return ColumnMetadata(name=name, data_type=dtype, nullable=nullable, is_primary_key=pk, is_foreign_key=False)


def table(name, *cols):
    return TableMetadata(name=name, estimated_row_count=0, columns=list(cols), indexes=[])


SRC = [
    table("dbo.Customers", col("CustomerId", "int", False, True)),
    table("dbo.AdverseAction", col("Id", "int", False, True), col("Note", "nvarchar(50)")),
]
DST = [table("customers", col("customer_id", "integer", False, True))]
CREATED = table("adverse_action", col("id", "integer", False, True), col("note", "character varying(50)"))


async def test_unmatched_table_is_created_mapped_and_approvable():
    m = await propose_mapping(SRC, DST)
    m.tables[1].status = "excluded"  # a human exclusion must not stop an explicit create
    scripts = []
    out = create_missing_tables(m, SRC, ["dbo.AdverseAction"], CFG,
                                run_ddl=lambda cfg, s: scripts.append(s), read=lambda cfg: DST + [CREATED])
    assert out == [{"source": "dbo.AdverseAction", "ok": True, "detail": "adverse_action"}]
    assert 'CREATE TABLE IF NOT EXISTS "public"."adverse_action"' in scripts[0] and "customers" not in scripts[0]
    t = next(x for x in m.tables if x.source == "dbo.AdverseAction")
    assert (t.dest, t.status, t.confidence) == ("adverse_action", "proposed", "generated")
    assert [(c.source, c.dest) for c in t.columns] == [("Id", "id"), ("Note", "note")]
    assert approve_where(m, {"exact", "generated"}) == 2  # the existing bulk button picks it up


async def test_refuses_mapped_unknown_and_taken_and_creates_nothing():
    m = await propose_mapping(SRC, DST)
    scripts = []
    out = create_missing_tables(m, SRC, ["dbo.Customers", "dbo.Nope"], CFG, run_ddl=lambda c, s: scripts.append(s))
    assert [r["ok"] for r in out] == [False, False] and "already mapped" in out[0]["detail"]
    assert scripts == []  # nothing to create, so no DDL ran
    twin = SRC + [table("dbo.adverse_action", col("Id", "int"))]  # same snake_case name as dbo.AdverseAction
    m2 = await propose_mapping(twin, DST)
    out = create_missing_tables(m2, twin, ["dbo.AdverseAction", "dbo.adverse_action"], CFG,
                                run_ddl=lambda c, s: scripts.append(s), read=lambda c: DST + [CREATED])
    assert [r["ok"] for r in out] == [False, True] or [r["ok"] for r in out] == [True, False]
    assert len(scripts) == 1 and scripts[0].count("CREATE TABLE") == 1  # only one of the twins is created


async def test_empty_destination_gets_every_approved_table_before_the_copy():
    from app.services.pg.create_tables import ensure_generated_tables

    m = await propose_mapping(SRC, [])  # no destination schema at all
    assert not m.destination_schema_exists
    approve_where(m, {"generated", "exact", "fuzzy"})
    scripts = []
    n = ensure_generated_tables(m, SRC, CFG, run_ddl=lambda c, s: scripts.append(s), read=lambda c: [])
    assert n == 2 and scripts[0].count("CREATE TABLE") == 2
    # a destination that already has the tables is left alone
    m2 = await propose_mapping(SRC, DST)
    assert ensure_generated_tables(m2, SRC, CFG, run_ddl=lambda c, s: scripts.append(s), read=lambda c: DST) == 0
