"""Windows-compatible Redis Streams routing & notification worker."""

import asyncio
import json
import logging
import os
import signal
import uuid
from datetime import UTC, datetime

import redis.asyncio as aioredis
from redis.exceptions import RedisError

from backend.app.core.config.settings import Settings, get_settings
from backend.app.db.session import get_session_factory
from backend.app.events.streams import (
    ensure_consumer_group,
    relay_pending_outbox_events,
)
from backend.app.models.entities import Post
from backend.app.routing.engine import route_post
from backend.app.services.notification_service import deliver_notification

logger = logging.getLogger(__name__)


async def process_post_stream_message(
    *,
    message_id: str,
    fields: dict[str, str],
    redis_client: aioredis.Redis,
    settings: Settings,
) -> bool:
    """Process one post.published message from Redis Streams idempotently."""
    payload = json.loads(fields.get("payload", "{}"))
    post_id = uuid.UUID(payload["post_id"])

    _, factory = get_session_factory(settings.database_url)
    async with factory() as db:
        post = await db.get(Post, post_id)
        if post is not None:
            await route_post(db, post=post, settings=settings)
            await relay_pending_outbox_events(db, redis_client, settings)
    await redis_client.xack(
        settings.redis_stream_posts, settings.redis_consumer_group, message_id
    )
    return True


async def process_notification_stream_message(
    *,
    message_id: str,
    fields: dict[str, str],
    redis_client: aioredis.Redis,
    settings: Settings,
) -> bool:
    """Process one notification.dispatch message from Redis Streams idempotently."""
    payload = json.loads(fields.get("payload", "{}"))
    notification_id = uuid.UUID(payload["notification_id"])

    _, factory = get_session_factory(settings.database_url)
    async with factory() as db:
        await deliver_notification(db, notification_id=notification_id, settings=settings)
    await redis_client.xack(
        settings.redis_stream_notifications, settings.redis_consumer_group, message_id
    )
    return True


async def _handle_failure(
    *,
    redis_client: aioredis.Redis,
    stream_name: str,
    message_id: str,
    fields: dict[str, str],
    exc: Exception,
    settings: Settings,
    max_attempts: int = 3,
) -> None:
    attempts = int(fields.get("attempts", "0")) + 1
    if attempts >= max_attempts:
        await redis_client.xadd(
            settings.redis_stream_dlq,
            {
                "source_stream": stream_name,
                "source_message_id": message_id,
                "event_type": fields.get("event_type", "unknown"),
                "payload": fields.get("payload", "{}"),
                "error": str(exc),
                "failed_at": datetime.now(UTC).isoformat(),
            },
        )
        await redis_client.xack(stream_name, settings.redis_consumer_group, message_id)
        logger.error("Moved message %s from %s to DLQ: %s", message_id, stream_name, exc)
    else:
        updated = dict(fields)
        updated["attempts"] = str(attempts)
        updated["last_error"] = str(exc)
        await redis_client.xadd(stream_name, updated)
        await redis_client.xack(stream_name, settings.redis_consumer_group, message_id)
        logger.warning("Re-queued message %s on %s (attempt %s)", message_id, stream_name, attempts)


async def run_worker_loop(stop_event: asyncio.Event | None = None) -> None:
    """Run outbox relay + Redis Streams consumer loop cleanly on Windows and POSIX."""
    settings = get_settings()
    if not settings.database_configured or not settings.database_url:
        logger.warning("DATABASE_URL not configured; worker sleeping until configured.")
        return
    if not settings.redis_configured or not settings.redis_url:
        logger.warning("REDIS_URL not configured; worker sleeping until configured.")
        return

    consumer_name = f"worker-{os.getpid()}"
    redis_client = aioredis.from_url(settings.redis_url, decode_responses=True)
    _, factory = get_session_factory(settings.database_url)

    try:
        await ensure_consumer_group(
            redis_client, settings.redis_stream_posts, settings.redis_consumer_group
        )
        await ensure_consumer_group(
            redis_client, settings.redis_stream_notifications, settings.redis_consumer_group
        )
        logger.info("Asama Redis Streams worker started (%s)", consumer_name)

        while stop_event is None or not stop_event.is_set():
            await redis_client.set(
                "asama:worker:heartbeat",
                datetime.now(UTC).isoformat(),
                ex=20,
            )

            async with factory() as db:
                await relay_pending_outbox_events(db, redis_client, settings)

            # Reclaim stale pending entries (idle > 30s) for crash recovery
            for stream_name, handler in (
                (settings.redis_stream_posts, process_post_stream_message),
                (settings.redis_stream_notifications, process_notification_stream_message),
            ):
                try:
                    reclaimed = await redis_client.xautoclaim(
                        name=stream_name,
                        groupname=settings.redis_consumer_group,
                        consumername=consumer_name,
                        min_idle_time=30000,
                        start_id="0-0",
                        count=10,
                    )
                    messages = reclaimed[1] if len(reclaimed) > 1 else []
                    for msg_id, fields in messages:
                        try:
                            await handler(
                                message_id=msg_id,
                                fields=fields,
                                redis_client=redis_client,
                                settings=settings,
                            )
                        except Exception as exc:  # noqa: BLE001
                            await _handle_failure(
                                redis_client=redis_client,
                                stream_name=stream_name,
                                message_id=msg_id,
                                fields=fields,
                                exc=exc,
                                settings=settings,
                            )
                except RedisError as exc:
                    logger.warning("xautoclaim error on %s: %s", stream_name, exc)

            # Read new messages
            try:
                batches = await redis_client.xreadgroup(
                    groupname=settings.redis_consumer_group,
                    consumername=consumer_name,
                    streams={
                        settings.redis_stream_posts: ">",
                        settings.redis_stream_notifications: ">",
                    },
                    count=10,
                    block=1000,
                )
            except RedisError as exc:
                logger.warning("xreadgroup error: %s", exc)
                await asyncio.sleep(2.0)
                continue

            for stream_name, entries in batches:
                handler = (
                    process_post_stream_message
                    if stream_name == settings.redis_stream_posts
                    else process_notification_stream_message
                )
                for msg_id, fields in entries:
                    try:
                        await handler(
                            message_id=msg_id,
                            fields=fields,
                            redis_client=redis_client,
                            settings=settings,
                        )
                    except Exception as exc:  # noqa: BLE001
                        await _handle_failure(
                            redis_client=redis_client,
                            stream_name=stream_name,
                            message_id=msg_id,
                            fields=fields,
                            exc=exc,
                            settings=settings,
                        )
    finally:
        await redis_client.aclose()


def main() -> None:
    """CLI entry point for launching the Redis Streams worker on Windows."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    stop_event = asyncio.Event()

    def _request_stop(*_args) -> None:
        stop_event.set()

    signal.signal(signal.SIGINT, _request_stop)
    signal.signal(signal.SIGTERM, _request_stop)
    asyncio.run(run_worker_loop(stop_event))


if __name__ == "__main__":
    main()
