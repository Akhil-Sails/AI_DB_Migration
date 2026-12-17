from sqlalchemy.ext.asyncio import AsyncSession

from app.models.schemas import ErrorRecordCreate
from app.repositories.errors import ErrorRepository


def _create_data(**overrides) -> ErrorRecordCreate:
    base = dict(
        session_id="sess-001",
        code="MIGRATION_FAILED",
        message="Migration failed: boom",
        stage="MIGRATE",
        actionable_for="developer",
        retryable=True,
    )
    base.update(overrides)
    return ErrorRecordCreate(**base)


async def test_create_and_get(db_session: AsyncSession) -> None:
    repo = ErrorRepository(db_session)
    record = await repo.create(_create_data())
    assert record.id is not None
    assert record.status == "active"

    fetched = await repo.get(record.id)
    assert fetched is not None
    assert fetched.code == "MIGRATION_FAILED"


async def test_get_returns_none_for_missing(db_session: AsyncSession) -> None:
    repo = ErrorRepository(db_session)
    assert await repo.get("nonexistent-id") is None


async def test_list_active_by_session_filters_role_and_status(db_session: AsyncSession) -> None:
    repo = ErrorRepository(db_session)
    await repo.create(_create_data(session_id="sess-A", actionable_for="developer"))
    await repo.create(_create_data(session_id="sess-A", actionable_for="tech_lead"))
    dismissed = await repo.create(_create_data(session_id="sess-A", actionable_for="developer"))
    await repo.create(_create_data(session_id="sess-B", actionable_for="developer"))
    await repo.dismiss(dismissed.id)

    devs = await repo.list_active_by_session("sess-A", "developer")
    leads = await repo.list_active_by_session("sess-A", "tech_lead")
    assert len(devs) == 1
    assert len(leads) == 1


async def test_dismiss_marks_status(db_session: AsyncSession) -> None:
    repo = ErrorRepository(db_session)
    record = await repo.create(_create_data())

    dismissed = await repo.dismiss(record.id)
    assert dismissed is not None
    assert dismissed.status == "dismissed"


async def test_dismiss_missing_returns_none(db_session: AsyncSession) -> None:
    repo = ErrorRepository(db_session)
    assert await repo.dismiss("ghost-id") is None
