from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.schemas import MigrationCheckpointUpsert
from app.repositories.migration_checkpoint import MigrationCheckpointRepository


def _data(**overrides) -> MigrationCheckpointUpsert:
    base = dict(
        session_id="sess-001",
        table_name="orders",
        batch_number=1,
        rows_completed=1000,
    )
    base.update(overrides)
    return MigrationCheckpointUpsert(**base)


async def test_upsert_creates_new(db_session: AsyncSession) -> None:
    repo = MigrationCheckpointRepository(db_session)
    cp = await repo.upsert(_data())
    assert cp.id is not None
    assert cp.rows_completed == 1000


async def test_upsert_updates_existing(db_session: AsyncSession) -> None:
    repo = MigrationCheckpointRepository(db_session)
    cp1 = await repo.upsert(_data(batch_number=1, rows_completed=1000))
    cp2 = await repo.upsert(_data(batch_number=2, rows_completed=2000))

    assert cp1.id == cp2.id
    assert cp2.batch_number == 2
    assert cp2.rows_completed == 2000


async def test_get_returns_checkpoint(db_session: AsyncSession) -> None:
    repo = MigrationCheckpointRepository(db_session)
    await repo.upsert(_data())

    cp = await repo.get("sess-001", "orders")
    assert cp is not None
    assert cp.table_name == "orders"


async def test_get_returns_none_when_absent(db_session: AsyncSession) -> None:
    repo = MigrationCheckpointRepository(db_session)
    assert await repo.get("no-session", "no-table") is None


async def test_different_tables_are_independent(db_session: AsyncSession) -> None:
    repo = MigrationCheckpointRepository(db_session)
    await repo.upsert(_data(table_name="orders"))
    await repo.upsert(_data(table_name="customers"))

    checkpoints = await repo.list_by_session("sess-001")
    assert len(checkpoints) == 2
    table_names = {cp.table_name for cp in checkpoints}
    assert table_names == {"orders", "customers"}


async def test_upsert_stores_fk_join_state(db_session: AsyncSession) -> None:
    repo = MigrationCheckpointRepository(db_session)
    state = {"order_id": 42, "cursor": "abc"}
    cp = await repo.upsert(_data(fk_join_state=state))
    assert cp.fk_join_state == state


async def test_upsert_stores_last_pk_value(db_session: AsyncSession) -> None:
    repo = MigrationCheckpointRepository(db_session)
    cp = await repo.upsert(_data(last_pk_value="1042"))
    assert cp.last_pk_value == "1042"

    cp = await repo.upsert(_data(last_pk_value="2084"))
    assert cp.last_pk_value == "2084"


async def test_get_completed_tables_only_includes_completed(db_session: AsyncSession) -> None:
    repo = MigrationCheckpointRepository(db_session)
    await repo.upsert(_data(table_name="orders", completed_at=datetime.now(UTC)))
    await repo.upsert(_data(table_name="customers"))

    completed = await repo.get_completed_tables("sess-001")
    assert completed == ["orders"]


async def test_clear_checkpoint_removes_row(db_session: AsyncSession) -> None:
    repo = MigrationCheckpointRepository(db_session)
    await repo.upsert(_data(table_name="orders"))

    await repo.clear_checkpoint("sess-001", "orders")

    assert await repo.get("sess-001", "orders") is None


async def test_upsert_shards_are_independent_rows(db_session: AsyncSession) -> None:
    repo = MigrationCheckpointRepository(db_session)
    shard0 = await repo.upsert(_data(shard_index=0, rows_completed=1000))
    shard1 = await repo.upsert(_data(shard_index=1, rows_completed=2000))

    assert shard0.id != shard1.id
    assert (await repo.get("sess-001", "orders", shard_index=0)).rows_completed == 1000
    assert (await repo.get("sess-001", "orders", shard_index=1)).rows_completed == 2000


async def test_upsert_same_shard_index_updates_in_place(db_session: AsyncSession) -> None:
    repo = MigrationCheckpointRepository(db_session)
    cp1 = await repo.upsert(_data(shard_index=1, rows_completed=1000))
    cp2 = await repo.upsert(_data(shard_index=1, rows_completed=2000))

    assert cp1.id == cp2.id
    assert cp2.rows_completed == 2000
    assert len(await repo.list_shards("sess-001", "orders")) == 1


async def test_get_defaults_to_shard_zero(db_session: AsyncSession) -> None:
    repo = MigrationCheckpointRepository(db_session)
    await repo.upsert(_data(shard_index=0, rows_completed=1000))
    await repo.upsert(_data(shard_index=1, rows_completed=2000))

    assert (await repo.get("sess-001", "orders")).rows_completed == 1000


async def test_list_shards_returns_all_ordered_by_index(db_session: AsyncSession) -> None:
    repo = MigrationCheckpointRepository(db_session)
    await repo.upsert(_data(shard_index=2, rows_completed=300))
    await repo.upsert(_data(shard_index=0, rows_completed=100))
    await repo.upsert(_data(shard_index=1, rows_completed=200))

    shards = await repo.list_shards("sess-001", "orders")
    assert [s.shard_index for s in shards] == [0, 1, 2]
    assert [s.rows_completed for s in shards] == [100, 200, 300]


async def test_upsert_stores_shard_bounds(db_session: AsyncSession) -> None:
    repo = MigrationCheckpointRepository(db_session)
    cp = await repo.upsert(
        _data(shard_index=1, shard_lower_pk="1000", shard_upper_pk="2000")
    )
    assert cp.shard_lower_pk == "1000"
    assert cp.shard_upper_pk == "2000"


async def test_get_completed_tables_requires_every_shard_complete(
    db_session: AsyncSession,
) -> None:
    repo = MigrationCheckpointRepository(db_session)
    await repo.upsert(_data(table_name="orders", shard_index=0, completed_at=datetime.now(UTC)))
    await repo.upsert(_data(table_name="orders", shard_index=1))  # still running

    assert await repo.get_completed_tables("sess-001") == []

    await repo.upsert(_data(table_name="orders", shard_index=1, completed_at=datetime.now(UTC)))

    assert await repo.get_completed_tables("sess-001") == ["orders"]


async def test_clear_checkpoint_removes_all_shards(db_session: AsyncSession) -> None:
    repo = MigrationCheckpointRepository(db_session)
    await repo.upsert(_data(table_name="orders", shard_index=0))
    await repo.upsert(_data(table_name="orders", shard_index=1))
    await repo.upsert(_data(table_name="orders", shard_index=2))

    await repo.clear_checkpoint("sess-001", "orders")

    assert await repo.list_shards("sess-001", "orders") == []
