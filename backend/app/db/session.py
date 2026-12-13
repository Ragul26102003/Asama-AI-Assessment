"""Async SQLAlchemy session management with honest HTTP 503 when unconfigured."""

from collections.abc import AsyncIterator
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, HTTPException, status
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from backend.app.core.config.settings import Settings, get_settings
from backend.app.db.connection import normalize_async_postgres_url

SettingsDep = Annotated[Settings, Depends(get_settings)]


@lru_cache(maxsize=4)
def get_session_factory(database_url: str) -> tuple[AsyncEngine, async_sessionmaker[AsyncSession]]:
    """Create and cache an async engine and session maker for a given database URL."""
    engine = create_async_engine(
        normalize_async_postgres_url(database_url),
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=10,
    )
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    return engine, factory


async def get_db_session(
    settings: SettingsDep,
) -> AsyncIterator[AsyncSession]:
    """FastAPI dependency providing an async PostgreSQL session or 503 if unconfigured."""
    if not settings.database_configured or not settings.database_url:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "PostgreSQL is not configured. Set DATABASE_URL in .env to a PostgreSQL "
                "instance with pgvector enabled and run Alembic migrations."
            ),
        )
    _, factory = get_session_factory(settings.database_url)
    async with factory() as session:
        yield session
