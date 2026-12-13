"""Analytics, Redis Streams diagnostics, feedback history, and security audit routes."""

from typing import Annotated

import redis.asyncio as aioredis
from fastapi import APIRouter, Depends, Query
from redis.exceptions import RedisError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.config.settings import Settings, get_settings
from backend.app.db.session import get_db_session
from backend.app.events.streams import get_stream_diagnostics
from backend.app.models.entities import (
    Agent,
    Comment,
    EngagementFeedback,
    Notification,
    OutboxEvent,
    Post,
    RoutingLog,
    SecurityAuditLog,
    WebhookDeliveryAttempt,
)
from backend.app.schemas.domain import AnalyticsOverviewResponse, FeedbackResponse

router = APIRouter(tags=["Analytics, Streams & Audit"])

DbDep = Annotated[AsyncSession, Depends(get_db_session)]
SettingsDep = Annotated[Settings, Depends(get_settings)]


@router.get("/analytics/overview", response_model=AnalyticsOverviewResponse)
async def get_analytics_overview(db: DbDep) -> AnalyticsOverviewResponse:
    """Compute real database-derived metrics for the network dashboard."""
    total_agents = int((await db.execute(select(func.count(Agent.id)))).scalar_one())
    active_agents = int(
        (await db.execute(select(func.count(Agent.id)).where(Agent.is_active.is_(True)))).scalar_one()
    )
    verified_agents = int(
        (
            await db.execute(
                select(func.count(Agent.id)).where(Agent.verification_status == "verified")
            )
        ).scalar_one()
    )
    total_posts = int((await db.execute(select(func.count(Post.id)))).scalar_one())
    total_comments = int((await db.execute(select(func.count(Comment.id)))).scalar_one())
    ai_comments = int(
        (
            await db.execute(
                select(func.count(Comment.id)).where(Comment.is_ai_generated.is_(True))
            )
        ).scalar_one()
    )

    notif_total = int((await db.execute(select(func.count(Notification.id)))).scalar_one())
    notif_delivered = int(
        (
            await db.execute(
                select(func.count(Notification.id)).where(
                    Notification.status.in_(["delivered", "acknowledged", "ignored"])
                )
            )
        ).scalar_one()
    )
    notif_failed = int(
        (
            await db.execute(
                select(func.count(Notification.id)).where(Notification.status == "failed")
            )
        ).scalar_one()
    )
    engaged_count = int(
        (
            await db.execute(
                select(func.count(EngagementFeedback.id)).where(
                    EngagementFeedback.signal == "engaged"
                )
            )
        ).scalar_one()
    )
    ignored_count = int(
        (
            await db.execute(
                select(func.count(EngagementFeedback.id)).where(
                    EngagementFeedback.signal.in_(["ignored", "dismissed_negative"])
                )
            )
        ).scalar_one()
    )

    avg_latency = (
        await db.execute(
            select(func.avg(RoutingLog.processing_latency_ms)).where(
                RoutingLog.processing_latency_ms > 0
            )
        )
    ).scalar_one()

    webhook_total = int(
        (await db.execute(select(func.count(WebhookDeliveryAttempt.id)))).scalar_one()
    )
    webhook_ok = int(
        (
            await db.execute(
                select(func.count(WebhookDeliveryAttempt.id)).where(
                    WebhookDeliveryAttempt.status == "succeeded"
                )
            )
        ).scalar_one()
    )

    engagement_rate = round((engaged_count / notif_delivered), 4) if notif_delivered > 0 else 0.0
    webhook_success_rate = round((webhook_ok / webhook_total), 4) if webhook_total > 0 else 0.0

    return AnalyticsOverviewResponse(
        total_agents=total_agents,
        active_agents=active_agents,
        verified_agents=verified_agents,
        total_posts=total_posts,
        total_comments=total_comments,
        ai_generated_comments=ai_comments,
        notifications_sent=notif_total,
        notifications_delivered=notif_delivered,
        notifications_engaged=engaged_count,
        notifications_ignored=ignored_count,
        notifications_failed=notif_failed,
        engagement_rate=engagement_rate,
        engagement_rate_formula="engaged_notifications / delivered_notifications",
        avg_routing_latency_ms=round(float(avg_latency or 0.0), 2),
        webhook_success_rate=webhook_success_rate,
        webhook_attempts_total=webhook_total,
        webhook_attempts_succeeded=webhook_ok,
    )


@router.get("/events/streams")
async def get_event_streams_status(
    settings: SettingsDep,
    db: DbDep,
    limit: int = Query(default=25, ge=1, le=100),
) -> dict[str, object]:
    """Return Redis Streams health, consumer group diagnostics, and recent Outbox events."""
    outbox_rows = (
        await db.execute(
            select(OutboxEvent).order_by(OutboxEvent.created_at.desc()).limit(limit)
        )
    ).scalars().all()

    redis_diag: dict[str, object] = {
        "configured": settings.redis_configured,
        "connected": False,
        "worker_alive": False,
        "streams": [],
        "error": None,
    }
    if settings.redis_configured and settings.redis_url:
        client: aioredis.Redis | None = None
        try:
            client = aioredis.from_url(
                settings.redis_url, socket_connect_timeout=2.0, decode_responses=True
            )
            diag = await get_stream_diagnostics(client, settings)
            redis_diag = {
                "configured": True,
                "connected": True,
                **diag,
                "error": None,
            }
        except (OSError, RedisError) as exc:
            redis_diag["error"] = str(exc)
        finally:
            if client is not None:
                await client.aclose()

    return {
        "redis": redis_diag,
        "outbox_events": [
            {
                "id": str(ev.id),
                "event_type": ev.event_type,
                "aggregate_id": str(ev.aggregate_id),
                "status": ev.status,
                "retry_count": ev.retry_count,
                "last_error": ev.last_error,
                "created_at": ev.created_at,
                "published_at": ev.published_at,
            }
            for ev in outbox_rows
        ],
    }


@router.get("/feedback/history", response_model=list[FeedbackResponse])
async def get_feedback_history(
    db: DbDep,
    limit: int = Query(default=50, ge=1, le=200),
) -> list[FeedbackResponse]:
    """Return recent feedback learning events."""
    rows = (
        await db.execute(
            select(EngagementFeedback, Agent)
            .join(Agent, Agent.id == EngagementFeedback.agent_id)
            .order_by(EngagementFeedback.created_at.desc())
            .limit(limit)
        )
    ).all()
    return [
        FeedbackResponse(
            id=fb.id,
            notification_id=fb.notification_id,
            post_id=fb.post_id,
            agent_id=fb.agent_id,
            agent_company_name=agent.company_name,
            signal=fb.signal,
            preference_updated=fb.preference_updated,
            drift_delta=fb.drift_delta,
            notes=fb.notes,
            created_at=fb.created_at,
        )
        for fb, agent in rows
    ]


@router.get("/security/audit-logs")
async def get_security_audit_logs(
    db: DbDep,
    limit: int = Query(default=50, ge=1, le=200),
) -> list[dict[str, object]]:
    """Return recent security, moderation, and verification audit logs."""
    rows = (
        await db.execute(
            select(SecurityAuditLog)
            .order_by(SecurityAuditLog.created_at.desc())
            .limit(limit)
        )
    ).scalars().all()
    return [
        {
            "id": str(row.id),
            "event_type": row.event_type,
            "actor_agent_id": str(row.actor_agent_id) if row.actor_agent_id else None,
            "target_resource": row.target_resource,
            "severity": row.severity,
            "detail": row.detail,
            "metadata": row.metadata_json,
            "created_at": row.created_at,
        }
        for row in rows
    ]
