from collections.abc import AsyncGenerator

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.main import app
from app.repositories.review_tokens import ReviewTokenRepository


@pytest.fixture
async def sessions_client(db_session: AsyncSession) -> AsyncGenerator[AsyncClient, None]:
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


async def test_create_review_link_returns_url_and_token(
    sessions_client: AsyncClient, db_session: AsyncSession
) -> None:
    response = await sessions_client.post("/api/sessions/review-link", json={"session_id": "sess-1"})

    assert response.status_code == 200
    data = response.json()["data"]
    assert "token" in data
    assert data["url"].endswith(f"/review?token={data['token']}")
    assert ":4200/review" in data["url"]

    repo = ReviewTokenRepository(db_session)
    record = await repo.get_by_token(data["token"])
    assert record is not None
    assert record.session_id == "sess-1"


async def test_create_review_link_expires_previous_token(
    sessions_client: AsyncClient, db_session: AsyncSession
) -> None:
    first = await sessions_client.post("/api/sessions/review-link", json={"session_id": "sess-1"})
    second = await sessions_client.post("/api/sessions/review-link", json={"session_id": "sess-1"})

    repo = ReviewTokenRepository(db_session)
    first_token = first.json()["data"]["token"]
    second_token = second.json()["data"]["token"]

    assert (await repo.get_by_token(first_token)).active is False
    assert (await repo.get_by_token(second_token)).active is True


async def test_validate_token_returns_valid_for_active_token(sessions_client: AsyncClient) -> None:
    create_response = await sessions_client.post(
        "/api/sessions/review-link", json={"session_id": "sess-1"}
    )
    token = create_response.json()["data"]["token"]

    response = await sessions_client.get("/api/sessions/validate-token", params={"token": token})

    assert response.status_code == 200
    assert response.json()["data"] == {"valid": True, "role": "tech_lead", "session_id": "sess-1"}


async def test_validate_token_returns_invalid_for_unknown_token(sessions_client: AsyncClient) -> None:
    response = await sessions_client.get("/api/sessions/validate-token", params={"token": "ghost"})

    assert response.status_code == 200
    assert response.json()["data"] == {"valid": False}
