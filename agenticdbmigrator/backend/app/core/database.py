from collections.abc import AsyncGenerator
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

RUNTIME_DIR = Path(".agenticdbmigrator")
DB_PATH = RUNTIME_DIR / "app.db"


class Base(DeclarativeBase):
    pass


def _build_engine(url: str | None = None):
    resolved = url or f"sqlite+aiosqlite:///{DB_PATH}"
    return create_async_engine(
        resolved,
        echo=False,
        connect_args={"check_same_thread": False},
    )


engine = _build_engine()
async_session_factory = async_sessionmaker(engine, expire_on_commit=False)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with async_session_factory() as session:
        yield session
