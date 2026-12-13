"""Redis Streams producers, consumer group management, and transactional outbox relay."""

import json
from datetime import UTC, datetime
from typing import Any

import redis.asyncio as aioredis
from redis.exceptions import RedisError, ResponseError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.config.settings import Settings
from backend.app.models.entities import OutboxEvent


async def ensure_consumer_group(
    redis_client: aioredis.Redis,
    stream_name: str,
    group_name: str,
) -> None:
    """Create a Redis Stream and consumer group idempotently."""
    try:
        await redis_client.xgroup_create(
            name=stream_name,
            groupname=group_name,
            id="0",
            mkstream=True,
        )
    except ResponseError as exc:
        if "BUSYGROUP" not in str(exc):
            raise


async def publish_stream_event(
    redis_client: aioredis.Redis,
    *,
    stream_name: str,
    event_id: str,
    event_type: str,
    aggregate_id: str,
    payload: dict[str, Any],
) -> str:
    """Publish a structured event onto a Redis Stream via XADD."""
    fields = {
        "event_id": event_id,
        "event_type": event_type,
        "aggregate_id": aggregate_id,
        "payload": json.dumps(payload),
        "attempts": "0",
        "published_at": datetime.now(UTC).isoformat(),
    }
    msg_id = await redis_client.xadd(stream_name, fields)
    return str(msg_id)


async def relay_pending_outbox_events(
    db: AsyncSession,
    redis_client: aioredis.Redis,
    settings: Settings,
    *,
    batch_size: int = 50,
) -> int:
    """Publish pending OutboxEvent rows to Redis Streams and mark them published."""
    rows = (
        await db.execute(
            select(OutboxEvent)
            .where(OutboxEvent.status == "pending")
            .order_by(OutboxEvent.created_at.asc())
            .limit(batch_size)
        )
    ).scalars().all()

    relayed = 0
    for event in rows:
        target_stream = (
            settings.redis_stream_notifications
            if event.event_type == "notification.dispatch"
            else settings.redis_stream_posts
        )
        try:
            await publish_stream_event(
                redis_client,
                stream_name=target_stream,
                event_id=str(event.id),
                event_type=event.event_type,
                aggregate_id=str(event.aggregate_id),
                payload=event.payload,
            )
            event.status = "published"
            event.published_at = datetime.now(UTC)
            event.last_error = None
            relayed += 1
        except RedisError as exc:
            event.retry_count += 1
            event.last_error = str(exc)

    if rows:
        await db.commit()
    return relayed


async def get_stream_diagnostics(
    redis_client: aioredis.Redis,
    settings: Settings,
) -> dict[str, Any]:
    """Inspect Redis Streams lengths, pending counts, DLQ count, and worker heartbeats."""
    streams_info: list[dict[str, Any]] = []
    for stream_name in (
        settings.redis_stream_posts,
        settings.redis_stream_notifications,
        settings.redis_stream_dlq,
    ):
        length = await redis_client.xlen(stream_name)
        pending_count = 0
        groups: list[dict[str, Any]] = []
        if stream_name != settings.redis_stream_dlq:
            try:
                raw_groups = await redis_client.xinfo_groups(stream_name)
                for grp in raw_groups:
                    groups.append(
                        {
                            "name": grp.get("name"),
                            "consumers": grp.get("consumers", 0),
                            "pending": grp.get("pending", 0),
                        }
                    )
                    pending_count += int(grp.get("pending", 0))
            except ResponseError:
                pass
        streams_info.append(
            {
                "stream": stream_name,
                "length": length,
                "pending": pending_count,
                "groups": groups,
            }
        )

    worker_heartbeat = await redis_client.get("asama:worker:heartbeat")
    return {
        "streams": streams_info,
        "worker_alive": worker_heartbeat is not None,
        "worker_last_heartbeat": worker_heartbeat,
    }
