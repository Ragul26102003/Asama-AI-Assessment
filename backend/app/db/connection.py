"""PostgreSQL + pgvector connection helper and honest readiness check."""

import asyncio
import time

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from backend.app.core.config.settings import Settings, sanitize_connection_error
from backend.app.schemas.health import DependencyCheck, DependencyStatus


def normalize_async_postgres_url(url: str) -> str:
    """Ensure PostgreSQL URLs use the psycopg async driver unless specified."""
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url[len("postgres://") :]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://") :]
    return url


def create_postgres_engine(database_url: str) -> AsyncEngine:
    """Create an async SQLAlchemy engine for PostgreSQL."""
    normalized_url = normalize_async_postgres_url(database_url)
    return create_async_engine(
        normalized_url,
        pool_pre_ping=True,
        connect_args={"connect_timeout": 2},
    )


async def check_postgres_health(settings: Settings) -> DependencyCheck:
    """Verify PostgreSQL connectivity and pgvector extension availability."""
    if not settings.database_configured or not settings.database_url:
        return DependencyCheck(
            name="postgresql",
            status=DependencyStatus.UNCONFIGURED,
            configured=False,
            required=True,
            detail=(
                "DATABASE_URL is not configured. Configure an external/managed PostgreSQL "
                "instance with pgvector enabled (or optional Docker Compose)."
            ),
            metadata={"pgvector_installed": False, "hnsw_ready": False},
        )

    engine: AsyncEngine | None = None
    start = time.perf_counter()
    try:
        engine = create_postgres_engine(settings.database_url)

        async def _probe() -> tuple[str | None, str | None]:
            async with engine.connect() as conn:
                version_row = await conn.execute(text("SELECT version()"))
                pg_version = version_row.scalar_one_or_none()
                ext_row = await conn.execute(
                    text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
                )
                vector_version = ext_row.scalar_one_or_none()
                return pg_version, vector_version

        pg_version, vector_version = await asyncio.wait_for(_probe(), timeout=3.0)
        latency_ms = round((time.perf_counter() - start) * 1000, 2)

        if not vector_version:
            return DependencyCheck(
                name="postgresql",
                status=DependencyStatus.DEGRADED,
                configured=True,
                required=True,
                detail=(
                    "Connected to PostgreSQL, but the pgvector extension is not enabled. "
                    "Run 'CREATE EXTENSION IF NOT EXISTS vector;' on the target database."
                ),
                latency_ms=latency_ms,
                metadata={
                    "target": settings.safe_database_target(),
                    "postgres_version": pg_version,
                    "pgvector_installed": False,
                    "hnsw_ready": False,
                },
            )

        return DependencyCheck(
            name="postgresql",
            status=DependencyStatus.HEALTHY,
            configured=True,
            required=True,
            detail="PostgreSQL connected and pgvector extension verified.",
            latency_ms=latency_ms,
            metadata={
                "target": settings.safe_database_target(),
                "postgres_version": pg_version,
                "pgvector_installed": True,
                "pgvector_version": vector_version,
                "hnsw_ready": True,
            },
        )
    except (OSError, TimeoutError, ValueError, SQLAlchemyError) as exc:
        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        return DependencyCheck(
            name="postgresql",
            status=DependencyStatus.UNAVAILABLE,
            configured=True,
            required=True,
            detail=f"PostgreSQL connection failed: {sanitize_connection_error(exc)}",
            latency_ms=latency_ms,
            metadata={
                "target": settings.safe_database_target(),
                "pgvector_installed": False,
                "hnsw_ready": False,
            },
        )
    finally:
        if engine is not None:
            await engine.dispose()
