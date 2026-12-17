from collections.abc import AsyncGenerator

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.main import app
from app.models.schemas import ErrorRecordCreate
from app.repositories.errors import ErrorRepository


@pytest.fixture
async def errors_client(db_session: AsyncSession) -> AsyncGenerator[AsyncClient, None]:
    async def _override_get_db() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            yield client
    finally:
        app.dependency_overrides.pop(get_db, None)


def _create_data(**overrides) -> ErrorRecordCreate:
    base = dict(
        session_id="sess-1",
        code="MIGRATION_FAILED",
        message="Migration failed: boom",
        stage="MIGRATE",
        actionable_for="developer",
        retryable=True,
    )
    base.update(overrides)
    return ErrorRecordCreate(**base)


# ── GET /api/errors ──────────────────────────────────────────────────────

async def test_list_errors_returns_active_for_role(
    errors_client: AsyncClient, db_session: AsyncSession
) -> None:
    repo = ErrorRepository(db_session)
    await repo.create(_create_data(actionable_for="developer"))
    await repo.create(_create_data(actionable_for="tech_lead"))
    await db_session.commit()

    response = await errors_client.get(
        "/api/errors", params={"session_id": "sess-1", "role": "developer"}
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert len(data) == 1
    assert data[0]["code"] == "MIGRATION_FAILED"
    assert data[0]["actionable_for"] == "developer"


async def test_list_errors_excludes_dismissed(
    errors_client: AsyncClient, db_session: AsyncSession
) -> None:
    repo = ErrorRepository(db_session)
    record = await repo.create(_create_data())
    await repo.dismiss(record.id)
    await db_session.commit()

    response = await errors_client.get(
        "/api/errors", params={"session_id": "sess-1", "role": "developer"}
    )

    assert response.json()["data"] == []


# ── PATCH /api/errors/{id}/dismiss ──────────────────────────────────────────

async def test_dismiss_error_marks_dismissed(
    errors_client: AsyncClient, db_session: AsyncSession
) -> None:
    repo = ErrorRepository(db_session)
    record = await repo.create(_create_data())
    await db_session.commit()

    response = await errors_client.patch(f"/api/errors/{record.id}/dismiss")

    assert response.status_code == 200
    assert response.json()["data"]["status"] == "dismissed"


async def test_dismiss_error_returns_404_when_missing(errors_client: AsyncClient) -> None:
    response = await errors_client.patch("/api/errors/nonexistent-id/dismiss")
    assert response.status_code == 404
