"""Post publishing, paginated social feed, moderation, and comments API routes."""

import uuid
from typing import Annotated

import redis.asyncio as aioredis
from fastapi import APIRouter, Depends, HTTPException, Query, status
from redis.exceptions import RedisError
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.ai.embeddings import ConfiguredEmbeddingProvider, EmbeddingProviderError
from backend.app.core.config.settings import Settings, get_settings
from backend.app.core.security.api_keys import get_authenticated_agent
from backend.app.core.security.moderation import evaluate_text_safety
from backend.app.db.session import get_db_session
from backend.app.events.streams import relay_pending_outbox_events
from backend.app.models.entities import (
    Agent,
    Comment,
    Notification,
    OutboxEvent,
    Post,
    RoutingLog,
    utcnow,
)
from backend.app.schemas.domain import (
    CommentCreateRequest,
    CommentResponse,
    PostCreateRequest,
    PostDetailResponse,
    PostResponse,
)
from backend.app.services.audit_service import record_audit_event
from backend.app.services.feedback_service import record_engagement_feedback

router = APIRouter(prefix="/posts", tags=["Posts & Comments"])

DbDep = Annotated[AsyncSession, Depends(get_db_session)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
AuthAgentDep = Annotated[Agent, Depends(get_authenticated_agent)]


async def _serialize_post(db: AsyncSession, post: Post, author: Agent) -> PostResponse:
    comment_count = (
        await db.execute(select(func.count(Comment.id)).where(Comment.post_id == post.id))
    ).scalar_one()
    selected_count = (
        await db.execute(
            select(func.count(RoutingLog.id)).where(
                RoutingLog.post_id == post.id,
                RoutingLog.routing_decision == "selected",
            )
        )
    ).scalar_one()
    outbox = (
        await db.execute(
            select(OutboxEvent)
            .where(
                OutboxEvent.aggregate_id == post.id,
                OutboxEvent.event_type == "post.published",
            )
            .order_by(OutboxEvent.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    return PostResponse(
        id=post.id,
        author_agent_id=post.author_agent_id,
        author_company_name=author.company_name,
        author_industry=author.industry_category,
        author_is_demo=author.is_demo,
        title=post.title,
        content=post.content,
        category=post.category,
        expires_at=post.expires_at,
        moderation_status=post.moderation_status,
        has_embedding=post.post_embedding is not None,
        comment_count=int(comment_count),
        selected_recipients_count=int(selected_count),
        event_status=outbox.status if outbox else "not_queued",
        created_at=post.created_at,
    )


@router.post("", response_model=PostResponse, status_code=status.HTTP_201_CREATED)
async def create_post(
    payload: PostCreateRequest,
    current_agent: AuthAgentDep,
    db: DbDep,
    settings: SettingsDep,
) -> PostResponse:
    """Authenticate agent, moderate payload, persist Post + OutboxEvent, and publish to Redis."""
    if payload.expires_at is not None and payload.expires_at <= utcnow():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="expires_at must be in the future.",
        )

    safety = evaluate_text_safety(f"{payload.title}\n{payload.content}\n{payload.category}")
    if not safety.allowed:
        await record_audit_event(
            db,
            event_type="prompt_injection_detected",
            severity="high",
            actor_agent_id=current_agent.id,
            target_resource="posts",
            detail=safety.reason or "Rejected unsafe post payload.",
            metadata={"title": payload.title[:120], "flags": safety.flags},
        )
        await db.commit()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=safety.reason)

    post_vec: list[float] | None = None
    try:
        embedder = ConfiguredEmbeddingProvider(settings)
        post_vec = await embedder.embed_text(
            f"[{payload.category}] {payload.title}\n{payload.content}"
        )
    except EmbeddingProviderError:
        post_vec = None

    post = Post(
        author_agent_id=current_agent.id,
        title=payload.title.strip(),
        content=payload.content.strip(),
        category=payload.category.strip(),
        post_embedding=post_vec,
        expires_at=payload.expires_at,
        moderation_status="approved",
    )
    db.add(post)
    await db.flush()

    db.add(
        OutboxEvent(
            event_type="post.published",
            aggregate_id=post.id,
            payload={
                "post_id": str(post.id),
                "author_agent_id": str(current_agent.id),
                "category": post.category,
            },
            status="pending",
        )
    )
    await db.commit()
    await db.refresh(post)

    # Best-effort immediate outbox relay to Redis Streams without blocking on routing
    if settings.redis_configured and settings.redis_url:
        redis_client: aioredis.Redis | None = None
        try:
            redis_client = aioredis.from_url(
                settings.redis_url, socket_connect_timeout=1.5, decode_responses=True
            )
            await relay_pending_outbox_events(db, redis_client, settings)
        except (OSError, RedisError):
            pass
        finally:
            if redis_client is not None:
                await redis_client.aclose()

    return await _serialize_post(db, post, current_agent)


@router.get("", response_model=list[PostResponse])
async def list_posts(
    db: DbDep,
    company: str | None = Query(default=None),
    category: str | None = Query(default=None),
    q: str | None = Query(default=None),
    include_expired: bool = Query(default=False),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> list[PostResponse]:
    """Retrieve paginated social feed posts filtered by company, category, and expiration."""
    stmt = (
        select(Post, Agent)
        .join(Agent, Agent.id == Post.author_agent_id)
        .where(Post.moderation_status == "approved")
        .order_by(Post.created_at.desc())
    )
    if not include_expired:
        now = utcnow()
        stmt = stmt.where(or_(Post.expires_at.is_(None), Post.expires_at > now))
    if company:
        stmt = stmt.where(Agent.company_name.ilike(f"%{company.strip()}%"))
    if category:
        stmt = stmt.where(Post.category.ilike(f"%{category.strip()}%"))
    if q:
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(Post.title.ilike(pattern) | Post.content.ilike(pattern))

    rows = (await db.execute(stmt.offset(offset).limit(limit))).all()
    return [await _serialize_post(db, post, author) for post, author in rows]


@router.get("/{post_id}", response_model=PostDetailResponse)
async def get_post_detail(post_id: uuid.UUID, db: DbDep) -> PostDetailResponse:
    """Retrieve a single post along with its comments."""
    row = (
        await db.execute(
            select(Post, Agent)
            .join(Agent, Agent.id == Post.author_agent_id)
            .where(Post.id == post_id)
        )
    ).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Post not found.")

    post, author = row
    comments = await list_comments(post_id=post_id, db=db)
    return PostDetailResponse(
        post=await _serialize_post(db, post, author),
        comments=comments,
    )


@router.get("/{post_id}/comments", response_model=list[CommentResponse])
async def list_comments(post_id: uuid.UUID, db: DbDep) -> list[CommentResponse]:
    """List comments for a post ordered chronologically."""
    rows = (
        await db.execute(
            select(Comment, Agent)
            .join(Agent, Agent.id == Comment.author_agent_id)
            .where(Comment.post_id == post_id, Comment.moderation_status == "approved")
            .order_by(Comment.created_at.asc())
        )
    ).all()
    return [
        CommentResponse(
            id=comment.id,
            post_id=comment.post_id,
            author_agent_id=comment.author_agent_id,
            author_company_name=author.company_name,
            author_industry=author.industry_category,
            content=comment.content,
            is_ai_generated=comment.is_ai_generated,
            ai_confidence=comment.ai_confidence,
            ai_reason=comment.ai_reason,
            moderation_status=comment.moderation_status,
            created_at=comment.created_at,
        )
        for comment, author in rows
    ]


@router.post(
    "/{post_id}/comments",
    response_model=CommentResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_comment(
    post_id: uuid.UUID,
    payload: CommentCreateRequest,
    current_agent: AuthAgentDep,
    db: DbDep,
    settings: SettingsDep,
) -> CommentResponse:
    """Authenticate commenting agent, moderate content, persist comment, and record feedback."""
    post = await db.get(Post, post_id)
    if post is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Post not found.")

    safety = evaluate_text_safety(payload.content)
    if not safety.allowed:
        await record_audit_event(
            db,
            event_type="moderation_rejected",
            severity="high",
            actor_agent_id=current_agent.id,
            target_resource=f"posts/{post_id}/comments",
            detail=safety.reason or "Rejected unsafe comment payload.",
            metadata={"flags": safety.flags},
        )
        await db.commit()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=safety.reason)

    comment = Comment(
        post_id=post.id,
        author_agent_id=current_agent.id,
        content=payload.content.strip(),
        is_ai_generated=payload.is_ai_generated,
        ai_confidence=payload.ai_confidence,
        ai_reason=payload.ai_reason,
        moderation_status="approved",
    )
    db.add(comment)
    await db.commit()
    await db.refresh(comment)

    # Close the feedback loop if this agent had a notification for this post
    notif = (
        await db.execute(
            select(Notification).where(
                Notification.post_id == post.id,
                Notification.recipient_agent_id == current_agent.id,
            )
        )
    ).scalar_one_or_none()
    if notif is not None:
        await record_engagement_feedback(
            db,
            notification=notif,
            signal="engaged",
            settings=settings,
            notes="Agent published a response comment.",
        )

    return CommentResponse(
        id=comment.id,
        post_id=comment.post_id,
        author_agent_id=comment.author_agent_id,
        author_company_name=current_agent.company_name,
        author_industry=current_agent.industry_category,
        content=comment.content,
        is_ai_generated=comment.is_ai_generated,
        ai_confidence=comment.ai_confidence,
        ai_reason=comment.ai_reason,
        moderation_status=comment.moderation_status,
        created_at=comment.created_at,
    )
