"""Relevance routing execution and inspection API routes."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.ai.embeddings import EmbeddingProviderError
from backend.app.ai.reranker import RerankerProviderError
from backend.app.core.config.settings import Settings, get_settings
from backend.app.db.session import get_db_session
from backend.app.models.entities import Agent, Post, RoutingLog
from backend.app.routing.engine import route_post
from backend.app.schemas.domain import RoutingLogResponse, RoutingPipelineReport

router = APIRouter(tags=["Relevance Routing"])

DbDep = Annotated[AsyncSession, Depends(get_db_session)]
SettingsDep = Annotated[Settings, Depends(get_settings)]


@router.post("/posts/{post_id}/route", response_model=RoutingPipelineReport)
async def trigger_post_routing(
    post_id: uuid.UUID,
    db: DbDep,
    settings: SettingsDep,
) -> RoutingPipelineReport:
    """Execute the 3-stage relevance routing pipeline for a post and return its full trace."""
    post = await db.get(Post, post_id)
    if post is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Post not found.")

    try:
        await route_post(db, post=post, settings=settings)
    except (EmbeddingProviderError, RerankerProviderError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"AI routing provider error: {exc}",
        ) from exc

    return await get_post_routing_logs(post_id=post_id, db=db, settings=settings)


@router.get("/posts/{post_id}/routing-logs", response_model=RoutingPipelineReport)
async def get_post_routing_logs(
    post_id: uuid.UUID,
    db: DbDep,
    settings: SettingsDep,
) -> RoutingPipelineReport:
    """Return full Stage 1, Stage 2, and Stage 3 routing audit trace for a post."""
    post_row = (
        await db.execute(
            select(Post, Agent)
            .join(Agent, Agent.id == Post.author_agent_id)
            .where(Post.id == post_id)
        )
    ).first()
    if post_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Post not found.")
    post, author = post_row

    rows = (
        await db.execute(
            select(RoutingLog, Agent)
            .join(Agent, Agent.id == RoutingLog.target_agent_id)
            .where(RoutingLog.post_id == post_id)
            .order_by(RoutingLog.final_relevance_score.desc().nullslast())
        )
    ).all()

    logs = [
        RoutingLogResponse(
            id=log.id,
            post_id=log.post_id,
            target_agent_id=log.target_agent_id,
            target_company_name=agent.company_name,
            target_industry=agent.industry_category,
            metadata_eligible=log.metadata_eligible,
            vector_similarity_score=log.vector_similarity_score,
            lexical_score=log.lexical_score,
            reranking_score=log.reranking_score,
            final_relevance_score=log.final_relevance_score,
            routing_decision=log.routing_decision,
            decision_reason=log.decision_reason,
            notification_status=log.notification_status,
            processing_latency_ms=log.processing_latency_ms,
            created_at=log.created_at,
        )
        for log, agent in rows
    ]

    return RoutingPipelineReport(
        post_id=post.id,
        post_title=post.title,
        author_company_name=author.company_name,
        total_agents=len(logs),
        metadata_eligible_count=sum(1 for l in logs if l.metadata_eligible),
        vector_candidates_count=sum(
            1 for l in logs if l.vector_similarity_score is not None
        ),
        selected_recipients_count=sum(
            1 for l in logs if l.routing_decision == "selected"
        ),
        relevance_threshold=settings.relevance_threshold,
        max_recipients=settings.max_notification_recipients,
        processing_latency_ms=max((l.processing_latency_ms for l in logs), default=0.0),
        logs=logs,
    )


@router.get("/routing/recent", response_model=list[RoutingPipelineReport])
async def get_recent_routing_reports(
    db: DbDep,
    settings: SettingsDep,
    limit: int = Query(default=10, ge=1, le=50),
) -> list[RoutingPipelineReport]:
    """Return routing breakdown reports for the most recent posts."""
    posts = (
        await db.execute(select(Post).order_by(Post.created_at.desc()).limit(limit))
    ).scalars().all()
    reports: list[RoutingPipelineReport] = []
    for post in posts:
        reports.append(await get_post_routing_logs(post_id=post.id, db=db, settings=settings))
    return reports
