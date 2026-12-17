from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.projects import ProjectRepository


async def test_get_or_create_by_source_creates_new_project(db_session: AsyncSession) -> None:
    repo = ProjectRepository(db_session)
    project = await repo.get_or_create_by_source(
        host="sql.example.com", database="Northwind",
        source_engine="SQL Server", target_engine="Elasticsearch",
    )
    assert project.source_host == "sql.example.com"
    assert project.source_database == "Northwind"
    assert project.name == "Northwind"


async def test_get_or_create_by_source_reuses_existing_project(db_session: AsyncSession) -> None:
    """The actual bug: every retried analyze call used to mint a brand-new project for the
    same connection. Calling this twice with the same host+database must return the same row."""
    repo = ProjectRepository(db_session)
    first = await repo.get_or_create_by_source(
        host="sql.example.com", database="Northwind",
        source_engine="SQL Server", target_engine="Elasticsearch",
    )
    second = await repo.get_or_create_by_source(
        host="sql.example.com", database="Northwind",
        source_engine="SQL Server", target_engine="Elasticsearch",
    )
    assert first.id == second.id

    all_projects = await repo.list()
    assert len(all_projects) == 1


async def test_get_or_create_by_source_is_case_insensitive(db_session: AsyncSession) -> None:
    repo = ProjectRepository(db_session)
    first = await repo.get_or_create_by_source(
        host="SQL.Example.com", database="Northwind",
        source_engine="SQL Server", target_engine="Elasticsearch",
    )
    second = await repo.get_or_create_by_source(
        host="sql.example.com", database="northwind",
        source_engine="SQL Server", target_engine="Elasticsearch",
    )
    assert first.id == second.id


async def test_get_or_create_by_source_different_database_creates_separate_project(
    db_session: AsyncSession,
) -> None:
    repo = ProjectRepository(db_session)
    first = await repo.get_or_create_by_source(
        host="sql.example.com", database="Northwind",
        source_engine="SQL Server", target_engine="Elasticsearch",
    )
    second = await repo.get_or_create_by_source(
        host="sql.example.com", database="AdventureWorks",
        source_engine="SQL Server", target_engine="Elasticsearch",
    )
    assert first.id != second.id


async def test_get_or_create_by_source_different_host_creates_separate_project(
    db_session: AsyncSession,
) -> None:
    repo = ProjectRepository(db_session)
    first = await repo.get_or_create_by_source(
        host="sql-a.example.com", database="Northwind",
        source_engine="SQL Server", target_engine="Elasticsearch",
    )
    second = await repo.get_or_create_by_source(
        host="sql-b.example.com", database="Northwind",
        source_engine="SQL Server", target_engine="Elasticsearch",
    )
    assert first.id != second.id


async def test_get_by_source_returns_none_when_absent(db_session: AsyncSession) -> None:
    repo = ProjectRepository(db_session)
    assert await repo.get_by_source("nowhere.example.com", "NoDb") is None


async def test_create_still_works_without_source_identity(db_session: AsyncSession) -> None:
    """Pre-existing rows (created before source_host/source_database existed) stay valid —
    the plain create() path still works with those fields left unset."""
    repo = ProjectRepository(db_session)
    project = await repo.create(name="Legacy", source_engine="SQL Server", target_engine="Elasticsearch")
    assert project.source_host is None
    assert project.source_database is None
