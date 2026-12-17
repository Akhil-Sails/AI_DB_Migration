from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import ReviewToken


class ReviewTokenRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(self, session_id: str, role: str = "tech_lead") -> ReviewToken:
        token = ReviewToken(session_id=session_id, role=role)
        self.session.add(token)
        await self.session.flush()
        return token

    async def get_by_token(self, token: str) -> ReviewToken | None:
        return await self.session.get(ReviewToken, token)

    async def expire_all_for_session(self, session_id: str) -> None:
        stmt = (
            update(ReviewToken)
            .where(ReviewToken.session_id == session_id, ReviewToken.active.is_(True))
            .values(active=False)
        )
        await self.session.execute(stmt)
        await self.session.flush()

    async def list_by_session(self, session_id: str) -> list[ReviewToken]:
        stmt = select(ReviewToken).where(ReviewToken.session_id == session_id)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())
