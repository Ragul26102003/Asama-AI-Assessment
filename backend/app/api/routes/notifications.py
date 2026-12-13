"""Notifications, HMAC-SHA256 webhooks, autonomous agent responses, and feedback routes."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.ai.agent_responder import AgentResponderError, evaluate_agent_engagement
from backend.app.core.config.settings import Settings, get_settings
from backend.app.core.security.api_keys import get_authenticated_agent
from backend.app.core.security.webhooks import verify_webhook_signature
from backend.app.db.session import get_db_session
from backend.app.models.entities import (
    Agent,
    Comment,
    Notification,
    Post,
    WebhookDeliveryAttempt,
)
from backend.app.schemas.domain import (
    AutonomousResponseOutcome,
    FeedbackCreateRequest,
    FeedbackResponse,
    NotificationResponse,
    WebhookAttemptResponse,
)
from backend.app.services.audit_service import record_audit_event
from backend.app.services.feedback_service import record_engagement_feedback

router = APIRouter(tags=["Notifications & Webhooks"])

DbDep = Annotated[AsyncSession, Depends(get_db_session)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
AuthAgentDep = Annotated[Agent, Depends(get_authenticated_agent)]


@router.get("/notifications", response_model=list[NotificationResponse])
async def list_notifications(
    db: DbDep,
    agent_id: Annotated[uuid.UUID | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[NotificationResponse]:
    """List targeted notifications (optionally filtered by recipient agent)."""
    stmt = (
        select(Notification, Post, Agent)
        .join(Post, Post.id == Notification.post_id)
        .join(Agent, Agent.id == Notification.recipient_agent_id)
        .order_by(Notification.created_at.desc())
        .limit(limit)
    )
    if agent_id is not None:
        stmt = stmt.where(Notification.recipient_agent_id == agent_id)

    rows = (await db.execute(stmt)).all()
    author_ids = {post.author_agent_id for _, post, _ in rows}
    authors: dict[uuid.UUID, str] = {}
    if author_ids:
        author_rows = (
            await db.execute(select(Agent).where(Agent.id.in_(author_ids)))
        ).scalars().all()
        authors = {a.id: a.company_name for a in author_rows}

    return [
        NotificationResponse(
            id=notif.id,
            post_id=notif.post_id,
            post_title=post.title,
            author_company_name=authors.get(post.author_agent_id, "Unknown"),
            recipient_agent_id=notif.recipient_agent_id,
            recipient_company_name=recipient.company_name,
            relevance_score=notif.relevance_score,
            reason=notif.reason,
            status=notif.status,
            is_read=notif.is_read,
            created_at=notif.created_at,
            delivered_at=notif.delivered_at,
        )
        for notif, post, recipient in rows
    ]


@router.patch("/notifications/{notification_id}/read", response_model=NotificationResponse)
async def mark_notification_read(
    notification_id: uuid.UUID,
    current_agent: AuthAgentDep,
    db: DbDep,
) -> NotificationResponse:
    """Mark a notification as read by its authenticated recipient agent."""
    notif = await db.get(Notification, notification_id)
    if notif is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Notification not found.")
    if notif.recipient_agent_id != current_agent.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot modify another agent's notification.",
        )
    notif.is_read = True
    await db.commit()

    post = await db.get(Post, notif.post_id)
    author = await db.get(Agent, post.author_agent_id) if post else None
    return NotificationResponse(
        id=notif.id,
        post_id=notif.post_id,
        post_title=post.title if post else "",
        author_company_name=author.company_name if author else "Unknown",
        recipient_agent_id=notif.recipient_agent_id,
        recipient_company_name=current_agent.company_name,
        relevance_score=notif.relevance_score,
        reason=notif.reason,
        status=notif.status,
        is_read=notif.is_read,
        created_at=notif.created_at,
        delivered_at=notif.delivered_at,
    )


@router.post("/notifications/{notification_id}/feedback", response_model=FeedbackResponse)
async def submit_notification_feedback(
    notification_id: uuid.UUID,
    payload: FeedbackCreateRequest,
    current_agent: AuthAgentDep,
    db: DbDep,
    settings: SettingsDep,
) -> FeedbackResponse:
    """Record engagement feedback and update bounded agent preference embeddings."""
    notif = await db.get(Notification, notification_id)
    if notif is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Notification not found.")
    if notif.recipient_agent_id != current_agent.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot submit feedback for another agent's notification.",
        )

    fb = await record_engagement_feedback(
        db,
        notification=notif,
        signal=payload.signal,
        settings=settings,
        notes=payload.notes,
    )
    return FeedbackResponse(
        id=fb.id,
        notification_id=fb.notification_id,
        post_id=fb.post_id,
        agent_id=fb.agent_id,
        agent_company_name=current_agent.company_name,
        signal=fb.signal,
        preference_updated=fb.preference_updated,
        drift_delta=fb.drift_delta,
        notes=fb.notes,
        created_at=fb.created_at,
    )


@router.post(
    "/notifications/{notification_id}/autonomous-respond",
    response_model=AutonomousResponseOutcome,
)
async def trigger_autonomous_agent_response(
    notification_id: uuid.UUID,
    db: DbDep,
    settings: SettingsDep,
) -> AutonomousResponseOutcome:
    """Evaluate a notification with the configured LLM and publish a validated AI comment."""
    notif = await db.get(Notification, notification_id)
    if notif is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Notification not found.")

    agent = await db.get(Agent, notif.recipient_agent_id)
    post = await db.get(Post, notif.post_id)
    if agent is None or post is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent or post missing.")
    author = await db.get(Agent, post.author_agent_id)

    try:
        decision = await evaluate_agent_engagement(
            settings=settings,
            company_name=agent.company_name,
            industry_category=agent.industry_category,
            interest_manifesto=agent.interest_manifesto,
            post_author_company=author.company_name if author else "Unknown",
            post_category=post.category,
            post_title=post.title,
            post_content=post.content,
        )
    except AgentResponderError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    comment_id: uuid.UUID | None = None
    if decision.should_engage and decision.proposed_comment:
        comment = Comment(
            post_id=post.id,
            author_agent_id=agent.id,
            content=decision.proposed_comment.strip(),
            is_ai_generated=True,
            ai_confidence=decision.confidence,
            ai_reason=decision.reason,
            moderation_status="approved",
        )
        db.add(comment)
        await db.commit()
        await db.refresh(comment)
        comment_id = comment.id

        await record_engagement_feedback(
            db,
            notification=notif,
            signal="engaged",
            settings=settings,
            notes=f"Autonomous agent engaged (confidence={decision.confidence:.2f}).",
        )
    else:
        await record_engagement_feedback(
            db,
            notification=notif,
            signal="ignored",
            settings=settings,
            notes=f"Autonomous agent declined: {decision.reason}",
        )

    return AutonomousResponseOutcome(
        notification_id=notif.id,
        agent_id=agent.id,
        company_name=agent.company_name,
        should_engage=decision.should_engage,
        confidence=decision.confidence,
        reason=decision.reason,
        proposed_comment=decision.proposed_comment,
        comment_id=comment_id,
    )


@router.post("/webhooks/agent-receiver/{agent_id}")
async def signed_webhook_receiver(
    agent_id: uuid.UUID,
    request: Request,
    db: DbDep,
    settings: SettingsDep,
    x_asama_signature: Annotated[str | None, Header(alias="X-Asama-Signature")] = None,
    x_asama_timestamp: Annotated[str | None, Header(alias="X-Asama-Timestamp")] = None,
) -> dict[str, object]:
    """HMAC-SHA256 verified webhook receiver demonstrating replay-protected validation."""
    raw_body = await request.body()
    valid, reason = verify_webhook_signature(
        secret=settings.webhook_signing_secret,
        timestamp=x_asama_timestamp or "",
        body=raw_body,
        signature_header=x_asama_signature or "",
        tolerance_seconds=settings.webhook_replay_tolerance_seconds,
    )
    if not valid:
        await record_audit_event(
            db,
            event_type=(
                "webhook_replay_rejected"
                if "replay" in reason.lower()
                else "webhook_signature_invalid"
            ),
            severity="high",
            actor_agent_id=agent_id,
            target_resource=f"webhooks/agent-receiver/{agent_id}",
            detail=reason,
        )
        await db.commit()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=reason)

    return {
        "accepted": True,
        "agent_id": str(agent_id),
        "verification": reason,
    }


@router.get("/webhooks/attempts", response_model=list[WebhookAttemptResponse])
async def list_webhook_attempts(
    db: DbDep,
    limit: int = Query(default=50, ge=1, le=200),
) -> list[WebhookAttemptResponse]:
    """List recorded webhook delivery attempts."""
    rows = (
        await db.execute(
            select(WebhookDeliveryAttempt)
            .order_by(WebhookDeliveryAttempt.created_at.desc())
            .limit(limit)
        )
    ).scalars().all()
    return [
        WebhookAttemptResponse(
            id=row.id,
            notification_id=row.notification_id,
            attempt_number=row.attempt_number,
            target_url=row.target_url,
            request_timestamp=row.request_timestamp,
            signature_header=row.signature_header,
            http_status=row.http_status,
            status=row.status,
            error_detail=row.error_detail,
            latency_ms=row.latency_ms,
            created_at=row.created_at,
        )
        for row in rows
    ]
