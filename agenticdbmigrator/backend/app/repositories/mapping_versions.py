from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import MappingVersion
from app.models.schemas import MappingVersionCreate


class MappingVersionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(self, data: MappingVersionCreate) -> MappingVersion:
        version = MappingVersion(**data.model_dump())
        self.session.add(version)
        await self.session.flush()
        return version

    async def list_by_mapping(self, mapping_id: str) -> list[MappingVersion]:
        stmt = (
            select(MappingVersion)
            .where(MappingVersion.mapping_id == mapping_id)
            .order_by(MappingVersion.version_number)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def get_latest(self, mapping_id: str) -> MappingVersion | None:
        stmt = (
            select(MappingVersion)
            .where(MappingVersion.mapping_id == mapping_id)
            .order_by(MappingVersion.version_number.desc())
            .limit(1)
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_latest_per_mapping(self, session_id: str) -> list[MappingVersion]:
        """Return the latest version of every mapping belonging to `session_id`."""
        subq = (
            select(
                MappingVersion.mapping_id,
                func.max(MappingVersion.version_number).label("max_version"),
            )
            .where(MappingVersion.session_id == session_id)
            .group_by(MappingVersion.mapping_id)
            .subquery()
        )
        stmt = select(MappingVersion).join(
            subq,
            (MappingVersion.mapping_id == subq.c.mapping_id)
            & (MappingVersion.version_number == subq.c.max_version),
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def update_status(self, mapping_id: str, status: str) -> MappingVersion | None:
        """Update the status of the latest version of `mapping_id`."""
        version = await self.get_latest(mapping_id)
        if version is None:
            return None
        version.status = status
        await self.session.flush()
        return version

    async def all_approved(self, session_id: str) -> bool:
        """Return True when every mapping is `approved` or `rejected` (rejected = excluded from migration)."""
        versions = await self.list_latest_per_mapping(session_id)
        if not versions:
            return False
        return all(v.status in ("approved", "rejected") for v in versions)

    @staticmethod
    def compute_diff(old_content: dict, new_content: dict) -> dict:
        added = {k: new_content[k] for k in new_content if k not in old_content}
        removed = {k: old_content[k] for k in old_content if k not in new_content}
        changed = {
            k: {"from": old_content[k], "to": new_content[k]}
            for k in old_content
            if k in new_content and old_content[k] != new_content[k]
        }
        return {"added": added, "removed": removed, "changed": changed}
