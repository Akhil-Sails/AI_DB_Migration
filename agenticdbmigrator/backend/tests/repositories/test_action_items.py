from sqlalchemy.ext.asyncio import AsyncSession

from app.models.schemas import ActionItemCreate
from app.repositories.action_items import ActionItemRepository


def _create_data(**overrides) -> ActionItemCreate:
    base = dict(
        session_id="sess-001",
        status="pending_approval",
        role="developer",
        description="Map orders table",
        stage="CLARIFY",
    )
    base.update(overrides)
    return ActionItemCreate(**base)


async def test_create_and_get(db_session: AsyncSession) -> None:
    repo = ActionItemRepository(db_session)
    item = await repo.create(_create_data())
    assert item.id is not None

    fetched = await repo.get(item.id)
    assert fetched is not None
    assert fetched.description == "Map orders table"


async def test_get_returns_none_for_missing(db_session: AsyncSession) -> None:
    repo = ActionItemRepository(db_session)
    assert await repo.get("nonexistent-id") is None


async def test_list_by_session(db_session: AsyncSession) -> None:
    repo = ActionItemRepository(db_session)
    await repo.create(_create_data(session_id="sess-A"))
    await repo.create(_create_data(session_id="sess-A"))
    await repo.create(_create_data(session_id="sess-B"))

    items = await repo.list_by_session("sess-A")
    assert len(items) == 2
    assert all(i.session_id == "sess-A" for i in items)


async def test_list_by_role_filters_role(db_session: AsyncSession) -> None:
    repo = ActionItemRepository(db_session)
    await repo.create(_create_data(role="developer"))
    await repo.create(_create_data(role="developer"))
    await repo.create(_create_data(role="tech_lead"))

    devs = await repo.list_by_role("developer", session_id="sess-001")
    leads = await repo.list_by_role("tech_lead", session_id="sess-001")
    assert len(devs) == 2
    assert len(leads) == 1


async def test_list_by_role_without_session_returns_all(db_session: AsyncSession) -> None:
    repo = ActionItemRepository(db_session)
    await repo.create(_create_data(session_id="sess-X", role="developer"))
    await repo.create(_create_data(session_id="sess-Y", role="developer"))

    all_dev = await repo.list_by_role("developer")
    assert len(all_dev) == 2


async def test_update_status(db_session: AsyncSession) -> None:
    repo = ActionItemRepository(db_session)
    item = await repo.create(_create_data(status="pending_approval"))

    updated = await repo.update_status(item.id, "confirmed")
    assert updated is not None
    assert updated.status == "confirmed"


async def test_update_status_missing_returns_none(db_session: AsyncSession) -> None:
    repo = ActionItemRepository(db_session)
    result = await repo.update_status("ghost-id", "confirmed")
    assert result is None


async def test_get_pending_count_excludes_resolved(db_session: AsyncSession) -> None:
    repo = ActionItemRepository(db_session)
    await repo.create(_create_data(status="pending_approval"))
    await repo.create(_create_data(status="changes_requested"))
    await repo.create(_create_data(status="confirmed"))
    await repo.create(_create_data(status="resolved"))

    count = await repo.get_pending_count("developer")
    assert count == 2  # pending_approval + changes_requested only
