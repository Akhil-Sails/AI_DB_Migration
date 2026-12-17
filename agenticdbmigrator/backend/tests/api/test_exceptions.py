from collections.abc import AsyncGenerator

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.main import app
from app.models.schemas import ErrorRecordCreate
from app.repositories.errors import ErrorRepository

@pytest.fixture
async def exceptions_client(db_session: AsyncSession) -> AsyncGenerator[AsyncClient, None]:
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

async def test_list_exceptions(exceptions_client: AsyncClient, db_session: AsyncSession) -> None:
    repo = ErrorRepository(db_session)
    await repo.create(ErrorRecordCreate(
        session_id="sess-exc-1",
        code="SOME_ERROR",
        message="An error happened",
        stage="MIGRATE",
        actionable_for="developer",
        retryable=True
    ))
    await db_session.commit()

    resp = await exceptions_client.get("/api/exceptions?session_id=sess-exc-1")
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert len(data) == 1
    assert data[0]["source"] == "error"
    assert data[0]["title"] == "An error happened"

async def test_resolve_exception_dismiss(exceptions_client: AsyncClient, db_session: AsyncSession) -> None:
    repo = ErrorRepository(db_session)
    record = await repo.create(ErrorRecordCreate(
        session_id="sess-exc-2",
        code="SOME_ERROR",
        message="An error happened",
        stage="MIGRATE",
        actionable_for="developer",
        retryable=True
    ))
    await db_session.commit()

    resp = await exceptions_client.post(
        f"/api/exceptions/error:{record.id}/resolve?session_id=sess-exc-2",
        json={"action_key": "error:dismiss"}
    )
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["status"] == "ok"
    assert data["action_key"] == "error:dismiss"
