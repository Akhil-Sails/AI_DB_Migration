from datetime import UTC, datetime

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import MigrationCheckpoint
from app.models.schemas import MigrationCheckpointUpsert


class MigrationCheckpointRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def upsert(self, data: MigrationCheckpointUpsert) -> MigrationCheckpoint:
        """Insert or update one shard's checkpoint.

        Keyed on (session_id, table_name, shard_index) — not just (session_id, table_name) —
        so a sharded table can hold one row per concurrent PK-range worker. Unsharded tables
        (the default, shard_index always 0) get exactly the same single-row behaviour as before.
        """
        stmt = select(MigrationCheckpoint).where(
            MigrationCheckpoint.session_id == data.session_id,
            MigrationCheckpoint.table_name == data.table_name,
            MigrationCheckpoint.shard_index == data.shard_index,
        )
        result = await self.session.execute(stmt)
        checkpoint = result.scalar_one_or_none()

        if checkpoint is None:
            checkpoint = MigrationCheckpoint(**data.model_dump())
            self.session.add(checkpoint)
        else:
            checkpoint.batch_number = data.batch_number
            checkpoint.rows_completed = data.rows_completed
            checkpoint.last_pk_value = data.last_pk_value
            checkpoint.fk_join_state = data.fk_join_state
            checkpoint.completed_at = data.completed_at
            checkpoint.shard_lower_pk = data.shard_lower_pk
            checkpoint.shard_upper_pk = data.shard_upper_pk
            checkpoint.updated_at = datetime.now(UTC)

        await self.session.flush()
        return checkpoint

    async def get(
        self, session_id: str, table_name: str, shard_index: int = 0
    ) -> MigrationCheckpoint | None:
        stmt = select(MigrationCheckpoint).where(
            MigrationCheckpoint.session_id == session_id,
            MigrationCheckpoint.table_name == table_name,
            MigrationCheckpoint.shard_index == shard_index,
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_shards(self, session_id: str, table_name: str) -> list[MigrationCheckpoint]:
        """All shard checkpoints for one table, ordered by shard_index.

        For an unsharded table this returns the same single row `get()` would.
        """
        stmt = (
            select(MigrationCheckpoint)
            .where(
                MigrationCheckpoint.session_id == session_id,
                MigrationCheckpoint.table_name == table_name,
            )
            .order_by(MigrationCheckpoint.shard_index)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def list_by_session(self, session_id: str) -> list[MigrationCheckpoint]:
        stmt = select(MigrationCheckpoint).where(
            MigrationCheckpoint.session_id == session_id
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def get_completed_tables(self, session_id: str) -> list[str]:
        """Return table names where EVERY shard checkpoint has a `completed_at` timestamp.

        For an unsharded table (always exactly one shard row) this is equivalent to the old
        single-row check. For a sharded table, the table isn't done until all its concurrent
        PK-range workers are.
        """
        stmt = (
            select(MigrationCheckpoint.table_name)
            .where(MigrationCheckpoint.session_id == session_id)
            .group_by(MigrationCheckpoint.table_name)
            .having(
                func.count(MigrationCheckpoint.id)
                == func.count(MigrationCheckpoint.completed_at)
            )
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def clear_checkpoint(self, session_id: str, table_name: str) -> None:
        """Delete the checkpoint for `table_name`, forcing a full re-migration (retry)."""
        stmt = delete(MigrationCheckpoint).where(
            MigrationCheckpoint.session_id == session_id,
            MigrationCheckpoint.table_name == table_name,
        )
        await self.session.execute(stmt)
        await self.session.flush()
