from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.review_tokens import ReviewTokenRepository
from app.services import session_manager


class _SessionFactory:
    """Wraps an existing AsyncSession as an async-context-manager factory."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def __call__(self) -> "_SessionFactory":
        return self

    async def __aenter__(self) -> AsyncSession:
        return self._session

    async def __aexit__(self, *exc: object) -> bool:
        return False


def test_get_local_ip_returns_a_string() -> None:
    ip = session_manager.get_local_ip()

    assert isinstance(ip, str)
    assert ip


async def test_generate_review_token_creates_active_token(db_session: AsyncSession) -> None:
    factory = _SessionFactory(db_session)

    token = await session_manager.generate_review_token("sess-1", factory)

    repo = ReviewTokenRepository(db_session)
    record = await repo.get_by_token(token)
    assert record is not None
    assert record.session_id == "sess-1"
    assert record.active is True


async def test_generate_review_token_expires_previous_token(db_session: AsyncSession) -> None:
    factory = _SessionFactory(db_session)

    first = await session_manager.generate_review_token("sess-1", factory)
    second = await session_manager.generate_review_token("sess-1", factory)

    repo = ReviewTokenRepository(db_session)
    assert (await repo.get_by_token(first)).active is False
    assert (await repo.get_by_token(second)).active is True


async def test_validate_token_returns_session_info_for_active_token(db_session: AsyncSession) -> None:
    factory = _SessionFactory(db_session)
    token = await session_manager.generate_review_token("sess-1", factory)

    info = await session_manager.validate_token(token, factory)

    assert info == {"session_id": "sess-1", "role": "tech_lead"}


async def test_validate_token_returns_none_for_unknown_token(db_session: AsyncSession) -> None:
    factory = _SessionFactory(db_session)

    assert await session_manager.validate_token("ghost", factory) is None


async def test_validate_token_returns_none_for_expired_token(db_session: AsyncSession) -> None:
    factory = _SessionFactory(db_session)
    token = await session_manager.generate_review_token("sess-1", factory)

    await session_manager.expire_token("sess-1", factory)

    assert await session_manager.validate_token(token, factory) is None
