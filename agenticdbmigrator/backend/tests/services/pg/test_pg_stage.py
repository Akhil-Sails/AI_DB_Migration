"""PostgreSQL stages (Compare, Map, Review, Approve) follow what was done for the current destination."""

import json

import pytest

from app.api.routes.pg_migration import FinalizeRequest, PiiApprove, approve_pii, finalize_mapping
from app.services.pg import mapping_store
from app.services.pg.config import PgConfig, set_pg_config
from app.services.pg.mapping import ColumnMapping, PgMapping, TableMapping
from app.services.pipeline_stage import pg_stage


def _table(source: str, status: str = "approved", unfed: list[str] | None = None, level: str = "exact") -> TableMapping:
    return TableMapping(source=source, dest=source.lower(), status=status, dest_required_unmapped=unfed or [],
                        columns=[ColumnMapping(source="id", dest="id", type_level=level)])


def _mapping(*tables: TableMapping) -> PgMapping:
    return PgMapping(destination_schema_exists=True, tables=list(tables), source_columns={}, dest_columns={})


@pytest.fixture(autouse=True)
def _workdir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # the stores use a relative .agenticdbmigrator folder
    set_pg_config(PgConfig(host="h", database="d"))


def test_issues_lists_unfed_required_and_bad_types_but_never_excluded_tables() -> None:
    m = _mapping(_table("A", unfed=["code"]), _table("B", level="incompatible"), _table("C", level="lossy"),
                 _table("D", status="excluded", unfed=["x"]), _table("E"))
    assert set(m.issues()) == {"A", "B", "C"}
    assert "1 required destination column(s) get no value: code" in m.issues()["A"][0]


def test_fingerprint_changes_when_a_decision_changes() -> None:
    m = _mapping(_table("A"))
    before = m.fingerprint()
    m.tables[0].status = "excluded"
    assert m.fingerprint() != before


def test_stage_follows_the_work_and_returns_to_compare_when_the_destination_changes() -> None:
    assert pg_stage() == "COMPARE"
    cfg = PgConfig(host="h", database="d")
    mapping_store.mark("compared", cfg.key)
    assert pg_stage() == "MAP"
    mapping_store.save_mapping(_mapping(_table("A", status="proposed")))
    mapping_store.mark("proposed", cfg.key)
    assert pg_stage() == "REVIEW"  # a table is still undecided
    mapping_store.save_mapping(_mapping(_table("A")))
    assert pg_stage() == "APPROVE"
    set_pg_config(PgConfig(host="h", database="other"))
    assert pg_stage() == "COMPARE"


def test_stage_is_connect_until_the_postgresql_connection_is_set() -> None:
    set_pg_config(PgConfig())
    assert pg_stage() == "CONNECT"


async def _finalize(accept: bool = False):
    resp = await finalize_mapping(FinalizeRequest(accept_warnings=accept))
    return resp.status_code, json.loads(resp.body)


async def test_approve_is_refused_while_a_table_would_fail_and_allowed_when_accepted() -> None:
    cfg = PgConfig(host="h", database="d")
    mapping_store.mark("compared", cfg.key)
    mapping_store.mark("proposed", cfg.key)
    mapping_store.save_mapping(_mapping(_table("A", unfed=["code"]), _table("B")))

    status, body = await _finalize()
    assert status == 409 and [b["source"] for b in body["blocking"]] == ["A"]
    assert pg_stage() == "APPROVE"

    status, body = await _finalize(accept=True)
    assert status == 200 and body["data"]["warnings_accepted"] == 1
    assert pg_stage() == "APPROVE"  # the PII review still has to be approved
    assert (await approve_pii(PiiApprove())).status_code == 200
    assert pg_stage() == "MIGRATE"


async def test_an_edit_after_approval_undoes_it() -> None:
    cfg = PgConfig(host="h", database="d")
    mapping_store.mark("compared", cfg.key)
    mapping_store.mark("proposed", cfg.key)
    m = _mapping(_table("A"))
    mapping_store.save_mapping(m)
    assert (await _finalize())[0] == 200 and (await approve_pii(PiiApprove())).status_code == 200 and pg_stage() == "MIGRATE"
    m.tables[0].status = "excluded"
    mapping_store.save_mapping(m)
    assert pg_stage() == "APPROVE"


async def test_approve_is_refused_while_a_table_is_undecided() -> None:
    mapping_store.mark("proposed", PgConfig(host="h", database="d").key)
    mapping_store.save_mapping(_mapping(_table("A", status="proposed")))
    assert (await _finalize())[0] == 409


async def test_approve_is_refused_when_every_table_is_excluded() -> None:
    mapping_store.mark("proposed", PgConfig(host="h", database="d").key)
    mapping_store.save_mapping(_mapping(_table("A", status="excluded")))
    status, body = await _finalize()
    assert status == 409 and "excluded" in body["error"]


async def test_copy_and_validate_results_belong_to_their_destination() -> None:
    from app.api.routes import pg_migration as r

    r._copy_state.update(running=False, tables={"A": {"status": "done"}}, key=PgConfig(host="h", database="d").key)
    assert json.loads((await r.copy_status()).body)["data"]["tables"] == {"A": {"status": "done"}}
    set_pg_config(PgConfig(host="h", database="another"))  # a new migration
    assert json.loads((await r.copy_status()).body)["data"]["tables"] == {}
    assert json.loads((await r.validate_status()).body)["data"]["tables"] == {}


def test_tables_are_not_created_under_another_naming_than_the_mapping() -> None:
    from app.services.pg.create_tables import ensure_generated_tables
    from app.models.schemas import TableMetadata

    m = PgMapping(destination_schema_exists=False, tables=[_table("order_items")], source_columns={}, dest_columns={})
    m.tables[0].dest = "order_items"
    src = [TableMetadata(name="order_items", estimated_row_count=0, columns=[], indexes=[])]
    cfg = PgConfig(host="h", database="d", naming="camel")
    with pytest.raises(ValueError, match="propose the mapping again"):
        ensure_generated_tables(m, src, cfg, run_ddl=lambda c, s: None, read=lambda c: [])


def test_a_table_whose_copy_failed_is_not_validated_as_matching(monkeypatch) -> None:
    from contextlib import nullcontext

    from app.services.pg import validate_rows

    monkeypatch.setattr(validate_rows, "create_engine", lambda url: type("E", (), {"connect": lambda s: nullcontext(), "dispose": lambda s: None})())
    monkeypatch.setattr(validate_rows.psycopg, "connect", lambda *a, **k: nullcontext())
    out = validate_rows.count_rows(_mapping(_table("A")), "x", PgConfig(host="h", database="d"), copy_failed={"A": "no FK source"})
    assert out["A"]["status"] == "error" and "no FK source" in out["A"]["error"]


A, B = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"


@pytest.fixture
def two_migrations():
    from contextlib import contextmanager

    from app.services import project_config

    @contextmanager
    def as_migration(pid):
        token = project_config._scope_id.set(pid)
        try:
            yield
        finally:
            project_config._scope_id.reset(token)

    return as_migration


def test_two_migrations_keep_their_own_mapping_progress_and_pii(two_migrations) -> None:
    from app.services.pg import pii

    cfg = PgConfig(host="h", database="d")
    with two_migrations(A):
        mapping_store.mark("proposed", cfg.key)
        mapping_store.save_mapping(_mapping(_table("OnlyA")))
        pii._save({"choice": "a"})
    with two_migrations(B):
        assert mapping_store.load_mapping() is None and mapping_store.milestones() == {} and pii._load() == {}
        mapping_store.mark("proposed", cfg.key)
        mapping_store.save_mapping(_mapping(_table("OnlyB")))
    with two_migrations(A):
        assert [t.source for t in mapping_store.load_mapping().tables] == ["OnlyA"] and pii._load() == {"choice": "a"}
    with two_migrations(B):
        assert [t.source for t in mapping_store.load_mapping().tables] == ["OnlyB"]
    assert mapping_store.load_mapping() is None  # a request naming no migration does not see either


def test_two_migrations_can_copy_at_the_same_time(two_migrations) -> None:
    from app.api.routes import pg_migration as r

    with two_migrations(A):
        r._copy_state.update(running=True, tables={"A1": {"status": "running"}})
    with two_migrations(B):
        assert r._copy_state["running"] is False and r._copy_state["tables"] == {}  # B is not blocked by A's copy
    assert r._copy_state.running_for(A) and not r._copy_state.running_for(B)
