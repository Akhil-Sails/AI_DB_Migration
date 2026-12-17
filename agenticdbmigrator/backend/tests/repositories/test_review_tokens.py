from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.review_tokens import ReviewTokenRepository


async def test_create_returns_active_token(db_session: AsyncSession) -> None:
    repo = ReviewTokenRepository(db_session)

    token = await repo.create(session_id="sess-1")

    assert token.token is not None
    assert token.session_id == "sess-1"
    assert token.role == "tech_lead"
    assert token.active is True


async def test_get_by_token_returns_none_for_unknown(db_session: AsyncSession) -> None:
    repo = ReviewTokenRepository(db_session)

    assert await repo.get_by_token("ghost") is None


async def test_get_by_token_returns_record(db_session: AsyncSession) -> None:
    repo = ReviewTokenRepository(db_session)
    token = await repo.create(session_id="sess-1")

    fetched = await repo.get_by_token(token.token)

    assert fetched is not None
    assert fetched.session_id == "sess-1"


async def test_expire_all_for_session_deactivates_existing_tokens(db_session: AsyncSession) -> None:
    repo = ReviewTokenRepository(db_session)
    first = await repo.create(session_id="sess-1")
    second = await repo.create(session_id="sess-1")

    await repo.expire_all_for_session("sess-1")

    assert (await repo.get_by_token(first.token)).active is False
    assert (await repo.get_by_token(second.token)).active is False


async def test_expire_all_for_session_does_not_affect_other_sessions(db_session: AsyncSession) -> None:
    repo = ReviewTokenRepository(db_session)
    other = await repo.create(session_id="sess-2")

    await repo.expire_all_for_session("sess-1")

    assert (await repo.get_by_token(other.token)).active is True


async def test_list_by_session_returns_all_tokens(db_session: AsyncSession) -> None:
    repo = ReviewTokenRepository(db_session)
    await repo.create(session_id="sess-1")
    await repo.create(session_id="sess-1")

    tokens = await repo.list_by_session("sess-1")

    assert len(tokens) == 2
