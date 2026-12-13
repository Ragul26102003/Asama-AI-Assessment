"""Redis Streams client helper and honest readiness check."""

import asyncio
import time

import redis.asyncio as aioredis
from redis.exceptions import RedisError

from backend.app.core.config.settings import Settings, sanitize_connection_error
from backend.app.schemas.health import DependencyCheck, DependencyStatus


async def check_redis_health(settings: Settings) -> DependencyCheck:
    """Verify Redis connectivity and Redis Streams compatibility (Redis >= 5.0)."""
    if not settings.redis_configured or not settings.redis_url:
        return DependencyCheck(
            name="redis",
            status=DependencyStatus.UNCONFIGURED,
            configured=False,
            required=True,
            detail=(
                "REDIS_URL is not configured. Configure an external/managed Redis instance "
                "with Redis Streams support (or optional Docker Compose)."
            ),
            metadata={
                "streams_supported": False,
                "posts_stream": settings.redis_stream_posts,
                "notifications_stream": settings.redis_stream_notifications,
                "consumer_group": settings.redis_consumer_group,
            },
        )

    client: aioredis.Redis | None = None
    start = time.perf_counter()
    try:
        client = aioredis.from_url(
            settings.redis_url,
            socket_connect_timeout=2.0,
            socket_timeout=2.0,
            decode_responses=True,
        )

        async def _probe() -> tuple[bool, str | None]:
            pong = await client.ping()
            info = await client.info("server")
            return bool(pong), info.get("redis_version")

        pong, redis_version = await asyncio.wait_for(_probe(), timeout=3.0)
        latency_ms = round((time.perf_counter() - start) * 1000, 2)

        if not pong:
            return DependencyCheck(
                name="redis",
                status=DependencyStatus.UNAVAILABLE,
                configured=True,
                required=True,
                detail="Redis did not respond to PING.",
                latency_ms=latency_ms,
                metadata={"target": settings.safe_redis_target(), "streams_supported": False},
            )

        major_version = 0
        if redis_version:
            try:
                major_version = int(str(redis_version).split(".")[0])
            except ValueError:
                major_version = 0

        streams_supported = major_version >= 5
        if not streams_supported:
            return DependencyCheck(
                name="redis",
                status=DependencyStatus.DEGRADED,
                configured=True,
                required=True,
                detail=(
                    f"Connected to Redis ({redis_version or 'unknown'}), but Redis 5.0+ "
                    "is required for Redis Streams."
                ),
                latency_ms=latency_ms,
                metadata={
                    "target": settings.safe_redis_target(),
                    "redis_version": redis_version,
                    "streams_supported": False,
                },
            )

        return DependencyCheck(
            name="redis",
            status=DependencyStatus.HEALTHY,
            configured=True,
            required=True,
            detail="Redis connected and Redis Streams support verified.",
            latency_ms=latency_ms,
            metadata={
                "target": settings.safe_redis_target(),
                "redis_version": redis_version,
                "streams_supported": True,
                "posts_stream": settings.redis_stream_posts,
                "notifications_stream": settings.redis_stream_notifications,
                "consumer_group": settings.redis_consumer_group,
            },
        )
    except (OSError, TimeoutError, ValueError, RedisError) as exc:
        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        return DependencyCheck(
            name="redis",
            status=DependencyStatus.UNAVAILABLE,
            configured=True,
            required=True,
            detail=f"Redis connection failed: {sanitize_connection_error(exc)}",
            latency_ms=latency_ms,
            metadata={
                "target": settings.safe_redis_target(),
                "streams_supported": False,
                "posts_stream": settings.redis_stream_posts,
                "notifications_stream": settings.redis_stream_notifications,
            },
        )
    finally:
        if client is not None:
            await client.aclose()
