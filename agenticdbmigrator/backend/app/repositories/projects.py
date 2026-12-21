from datetime import UTC, datetime

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import MigrationRun, Project


class ProjectRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def create(
        self,
        name: str,
        source_engine: str,
        target_engine: str,
        status: str = "active",
        source_host: str | None = None,
        source_database: str | None = None,
        config_snapshot: dict | None = None,
    ) -> Project:
        project = Project(
            name=name,
            source_engine=source_engine,
            target_engine=target_engine,
            status=status,
            source_host=source_host,
            source_database=source_database,
            config_snapshot=config_snapshot,
        )
        self.db.add(project)
        await self.db.flush()
        return project

    async def get_by_source(self, host: str, database: str) -> Project | None:
        """Look up a project by its real connection identity (case-insensitive)."""
        result = await self.db.execute(
            select(Project).where(
                func.lower(Project.source_host) == host.lower(),
                func.lower(Project.source_database) == database.lower(),
            )
        )
        return result.scalars().first()

    async def get_or_create_by_source(
        self, host: str, database: str, source_engine: str, target_engine: str
    ) -> Project:
        """Reuse the project already tracking this SQL Server host+database, or create one.

        Prevents the bug where every analyze/scan-convert call without an explicit
        `project_id` minted a brand-new Project row for the same connection — a retry, a
        page refresh mid-analysis, or re-testing the connection all used to duplicate it.
        """
        existing = await self.get_by_source(host, database)
        if existing is not None:
            return existing
        return await self.create(
            name=database,
            source_engine=source_engine,
            target_engine=target_engine,
            source_host=host,
            source_database=database,
        )

    async def get(self, project_id: str) -> Project | None:
        return await self.db.get(Project, project_id)

    async def list(self) -> list[Project]:
        result = await self.db.execute(
            select(Project).order_by(Project.created_at.desc())
        )
        return list(result.scalars().all())

    async def update_status(self, project_id: str, status: str) -> None:
        project = await self.get(project_id)
        if project:
            project.status = status
            await self.db.flush()

    async def mark_deployed(self, project_id: str, ts: datetime | None = None) -> None:
        project = await self.get(project_id)
        if project:
            project.last_deployed_at = ts or datetime.now(UTC)
            await self.db.flush()

    async def delete(self, project_id: str) -> None:
        await self.db.execute(
            update(MigrationRun)
            .where(MigrationRun.project_id == project_id)
            .values(project_id=None)
        )
        project = await self.get(project_id)
        if project:
            await self.db.delete(project)
        await self.db.flush()
