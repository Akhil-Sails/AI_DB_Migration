from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.migration_runs import MigrationRunRepository
from app.repositories.projects import ProjectRepository
from app.services.projects import get_project_portfolio_card


async def _make_project(db_session: AsyncSession):
    return await ProjectRepository(db_session).create(
        name="Northwind", source_engine="SQL Server", target_engine="Elasticsearch"
    )


async def test_portfolio_card_in_progress_while_validating(db_session: AsyncSession) -> None:
    """A run that finished MIGRATE and is now validating must still read as in_progress,
    not silently fall through the status classification."""
    project = await _make_project(db_session)
    await MigrationRunRepository(db_session).create_run(
        source="direct", project_id=project.id, status="validating", current_stage="VALIDATE"
    )
    await db_session.commit()

    card = await get_project_portfolio_card(db_session, project)
    assert card["status"] == "in_progress"


async def test_portfolio_card_surfaces_completed_with_issues(db_session: AsyncSession) -> None:
    """The actual bug: a run that finished with validation failures used to collapse into
    the same generic "completed" label as a clean run, hiding that something needs attention."""
    project = await _make_project(db_session)
    await MigrationRunRepository(db_session).create_run(
        source="direct", project_id=project.id,
        status="completed_with_issues", current_stage="COMPLETE",
    )
    await db_session.commit()

    card = await get_project_portfolio_card(db_session, project)
    assert card["status"] == "completed_with_issues"
    assert card["progress"] == 100


async def test_portfolio_card_shows_clean_completed(db_session: AsyncSession) -> None:
    project = await _make_project(db_session)
    await MigrationRunRepository(db_session).create_run(
        source="direct", project_id=project.id, status="completed", current_stage="COMPLETE",
    )
    await db_session.commit()

    card = await get_project_portfolio_card(db_session, project)
    assert card["status"] == "completed"
    assert card["progress"] == 100


async def test_portfolio_card_no_runs_is_active(db_session: AsyncSession) -> None:
    project = await _make_project(db_session)
    card = await get_project_portfolio_card(db_session, project)
    assert card["status"] == "active"
