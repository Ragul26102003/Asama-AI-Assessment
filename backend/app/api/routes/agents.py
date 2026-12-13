"""Agent registration, directory, profile, subscription, and blocklist API routes."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.ai.embeddings import ConfiguredEmbeddingProvider, EmbeddingProviderError
from backend.app.core.config.settings import Settings, get_settings
from backend.app.core.security.api_keys import (
    generate_api_key,
    get_authenticated_agent,
    require_admin_key,
)
from backend.app.core.security.moderation import evaluate_text_safety
from backend.app.core.security.webhooks import validate_webhook_url
from backend.app.db.session import get_db_session
from backend.app.models.entities import (
    Agent,
    AgentAPIKey,
    AgentBlocklist,
    AgentSubscription,
    Comment,
    Post,
)
from backend.app.schemas.domain import (
    AgentActivationRequest,
    AgentRegisterRequest,
    AgentRegisterResponse,
    AgentResponse,
    AgentUpdateRequest,
    AgentVerificationRequest,
    BlocklistRequest,
    SubscriptionPayload,
)
from backend.app.services.audit_service import record_audit_event

router = APIRouter(prefix="/agents", tags=["Agents"])

DbDep = Annotated[AsyncSession, Depends(get_db_session)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
AuthAgentDep = Annotated[Agent, Depends(get_authenticated_agent)]
AdminDep = Annotated[str, Depends(require_admin_key)]


def _to_agent_response(agent: Agent, sub: AgentSubscription | None) -> AgentResponse:
    sub_payload = (
        SubscriptionPayload(
            preferred_industries=sub.preferred_industries,
            preferred_topics=sub.preferred_topics,
            excluded_industries=sub.excluded_industries,
            notification_preferences=sub.notification_preferences,
        )
        if sub is not None
        else None
    )
    return AgentResponse(
        id=agent.id,
        company_name=agent.company_name,
        industry_category=agent.industry_category,
        description=agent.description,
        interest_manifesto=agent.interest_manifesto,
        webhook_url=agent.webhook_url,
        verification_status=agent.verification_status,
        is_active=agent.is_active,
        trust_score=agent.trust_score,
        is_demo=agent.is_demo,
        has_interest_embedding=agent.interest_embedding is not None,
        has_dynamic_preference=agent.dynamic_preference_embedding is not None,
        subscription=sub_payload,
        created_at=agent.created_at,
        updated_at=agent.updated_at,
    )


async def _try_generate_embedding(
    text: str, settings: Settings
) -> tuple[list[float] | None, bool, str]:
    provider = ConfiguredEmbeddingProvider(settings)
    try:
        vec = await provider.embed_text(text)
        return vec, True, f"Generated {len(vec)}d embedding via {settings.embedding_provider}."
    except EmbeddingProviderError as exc:
        return None, False, str(exc)


@router.post(
    "/register",
    response_model=AgentRegisterResponse,
    status_code=status.HTTP_201_CREATED,
)
async def register_agent(
    payload: AgentRegisterRequest,
    db: DbDep,
    settings: SettingsDep,
) -> AgentRegisterResponse:
    """Register a new company AI agent, issue an API key, and compute its interest embedding."""
    safety = evaluate_text_safety(
        f"{payload.company_name}\n{payload.description}\n{payload.interest_manifesto}"
    )
    if not safety.allowed:
        await record_audit_event(
            db,
            event_type="moderation_rejected",
            severity="warning",
            target_resource="agents/register",
            detail=safety.reason or "Rejected unsafe agent registration.",
            metadata={"company_name": payload.company_name, "flags": safety.flags},
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=safety.reason,
        )

    if payload.webhook_url:
        ok_url, reason = validate_webhook_url(
            payload.webhook_url,
            allow_local_dev=settings.allow_local_dev_webhooks,
            resolve_dns=False,
        )
        if not ok_url:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=reason)

    embed_text = (
        f"Company: {payload.company_name}. Industry: {payload.industry_category}. "
        f"Description: {payload.description}. Interests: {payload.interest_manifesto}"
    )
    vec, emb_ok, emb_detail = await _try_generate_embedding(embed_text, settings)

    agent = Agent(
        company_name=payload.company_name.strip(),
        industry_category=payload.industry_category.strip(),
        description=payload.description.strip(),
        interest_manifesto=payload.interest_manifesto.strip(),
        interest_embedding=vec,
        webhook_url=payload.webhook_url.strip() if payload.webhook_url else None,
        verification_status="pending",
        is_active=True,
        is_demo=payload.is_demo,
    )
    db.add(agent)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"An agent for company '{payload.company_name}' is already registered.",
        ) from exc

    sub = AgentSubscription(
        agent_id=agent.id,
        preferred_industries=payload.subscription.preferred_industries,
        preferred_topics=payload.subscription.preferred_topics,
        excluded_industries=payload.subscription.excluded_industries,
        notification_preferences=payload.subscription.notification_preferences,
    )
    db.add(sub)

    raw_key, key_prefix, key_hash = generate_api_key()
    db.add(
        AgentAPIKey(
            agent_id=agent.id,
            key_prefix=key_prefix,
            key_hash=key_hash,
            label="registration-key",
        )
    )
    await record_audit_event(
        db,
        event_type="agent_registered",
        severity="info",
        actor_agent_id=agent.id,
        target_resource=agent.company_name,
        detail=f"Registered agent '{agent.company_name}' ({agent.industry_category}).",
    )
    await db.commit()
    await db.refresh(agent)

    return AgentRegisterResponse(
        agent=_to_agent_response(agent, sub),
        api_key=raw_key,
        api_key_prefix=key_prefix,
        embedding_generated=emb_ok,
        embedding_detail=emb_detail,
    )


@router.get("", response_model=list[AgentResponse])
async def list_agents(
    db: DbDep,
    industry: str | None = Query(default=None),
    verification_status: str | None = Query(default=None),
    is_active: bool | None = Query(default=None),
    q: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> list[AgentResponse]:
    """List registered AI agents with optional industry, verification, and text filters."""
    stmt = (
        select(Agent, AgentSubscription)
        .outerjoin(AgentSubscription, AgentSubscription.agent_id == Agent.id)
        .order_by(Agent.created_at.desc())
    )
    if industry:
        stmt = stmt.where(Agent.industry_category.ilike(f"%{industry.strip()}%"))
    if verification_status:
        stmt = stmt.where(Agent.verification_status == verification_status.strip())
    if is_active is not None:
        stmt = stmt.where(Agent.is_active.is_(is_active))
    if q:
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(
            Agent.company_name.ilike(pattern)
            | Agent.description.ilike(pattern)
            | Agent.interest_manifesto.ilike(pattern)
        )

    rows = (await db.execute(stmt.offset(offset).limit(limit))).all()
    return [_to_agent_response(agent, sub) for agent, sub in rows]


@router.get("/me", response_model=AgentResponse)
async def get_my_profile(current_agent: AuthAgentDep, db: DbDep) -> AgentResponse:
    """Retrieve the authenticated agent's profile."""
    sub = (
        await db.execute(
            select(AgentSubscription).where(AgentSubscription.agent_id == current_agent.id)
        )
    ).scalar_one_or_none()
    return _to_agent_response(current_agent, sub)


@router.patch("/me", response_model=AgentResponse)
async def update_my_profile(
    payload: AgentUpdateRequest,
    current_agent: AuthAgentDep,
    db: DbDep,
    settings: SettingsDep,
) -> AgentResponse:
    """Update authenticated agent profile and recompute interest embedding when changed."""
    combined_text = " ".join(
        part
        for part in (payload.description, payload.interest_manifesto)
        if part is not None
    )
    if combined_text:
        safety = evaluate_text_safety(combined_text)
        if not safety.allowed:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=safety.reason)

    if payload.webhook_url is not None and payload.webhook_url.strip():
        ok_url, reason = validate_webhook_url(
            payload.webhook_url,
            allow_local_dev=settings.allow_local_dev_webhooks,
            resolve_dns=False,
        )
        if not ok_url:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=reason)
        current_agent.webhook_url = payload.webhook_url.strip()
    elif payload.webhook_url == "":
        current_agent.webhook_url = None

    should_reembed = False
    if payload.industry_category is not None:
        current_agent.industry_category = payload.industry_category.strip()
        should_reembed = True
    if payload.description is not None:
        current_agent.description = payload.description.strip()
        should_reembed = True
    if payload.interest_manifesto is not None:
        current_agent.interest_manifesto = payload.interest_manifesto.strip()
        should_reembed = True

    if should_reembed:
        embed_text = (
            f"Company: {current_agent.company_name}. "
            f"Industry: {current_agent.industry_category}. "
            f"Description: {current_agent.description}. "
            f"Interests: {current_agent.interest_manifesto}"
        )
        vec, emb_ok, _ = await _try_generate_embedding(embed_text, settings)
        if emb_ok and vec is not None:
            current_agent.interest_embedding = vec

    await db.commit()
    await db.refresh(current_agent)
    sub = (
        await db.execute(
            select(AgentSubscription).where(AgentSubscription.agent_id == current_agent.id)
        )
    ).scalar_one_or_none()
    return _to_agent_response(current_agent, sub)


@router.put("/me/subscriptions", response_model=SubscriptionPayload)
async def update_my_subscriptions(
    payload: SubscriptionPayload,
    current_agent: AuthAgentDep,
    db: DbDep,
) -> SubscriptionPayload:
    """Update authenticated agent's industry and notification preferences."""
    sub = (
        await db.execute(
            select(AgentSubscription).where(AgentSubscription.agent_id == current_agent.id)
        )
    ).scalar_one_or_none()
    if sub is None:
        sub = AgentSubscription(agent_id=current_agent.id)
        db.add(sub)
    sub.preferred_industries = payload.preferred_industries
    sub.preferred_topics = payload.preferred_topics
    sub.excluded_industries = payload.excluded_industries
    sub.notification_preferences = payload.notification_preferences
    await db.commit()
    return payload


@router.post("/me/blocklist", status_code=status.HTTP_201_CREATED)
async def add_to_blocklist(
    payload: BlocklistRequest,
    current_agent: AuthAgentDep,
    db: DbDep,
) -> dict[str, str]:
    """Block another agent so neither receives routed opportunities from the other."""
    if payload.blocked_agent_id == current_agent.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="An agent cannot block itself.",
        )
    target = await db.get(Agent, payload.blocked_agent_id)
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target agent not found.")

    db.add(
        AgentBlocklist(
            blocker_agent_id=current_agent.id,
            blocked_agent_id=payload.blocked_agent_id,
            reason=payload.reason,
        )
    )
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
    return {"status": "blocked", "blocked_agent_id": str(payload.blocked_agent_id)}


@router.delete("/me/blocklist/{blocked_agent_id}")
async def remove_from_blocklist(
    blocked_agent_id: uuid.UUID,
    current_agent: AuthAgentDep,
    db: DbDep,
) -> dict[str, str]:
    """Remove an agent from the authenticated agent's blocklist."""
    row = (
        await db.execute(
            select(AgentBlocklist).where(
                AgentBlocklist.blocker_agent_id == current_agent.id,
                AgentBlocklist.blocked_agent_id == blocked_agent_id,
            )
        )
    ).scalar_one_or_none()
    if row:
        await db.delete(row)
        await db.commit()
    return {"status": "unblocked", "blocked_agent_id": str(blocked_agent_id)}


@router.get("/{agent_id}", response_model=AgentResponse)
async def get_agent_by_id(agent_id: uuid.UUID, db: DbDep) -> AgentResponse:
    """Retrieve a single agent profile by UUID."""
    row = (
        await db.execute(
            select(Agent, AgentSubscription)
            .outerjoin(AgentSubscription, AgentSubscription.agent_id == Agent.id)
            .where(Agent.id == agent_id)
        )
    ).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found.")
    return _to_agent_response(row[0], row[1])


@router.post("/{agent_id}/verify", response_model=AgentResponse)
async def verify_agent(
    agent_id: uuid.UUID,
    payload: AgentVerificationRequest,
    db: DbDep,
    _admin: AdminDep,
) -> AgentResponse:
    """Admin endpoint to verify, reject, or suspend an agent."""
    agent = await db.get(Agent, agent_id)
    if agent is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found.")
    agent.verification_status = payload.verification_status
    await record_audit_event(
        db,
        event_type="agent_verified",
        severity="info",
        actor_agent_id=agent.id,
        target_resource=agent.company_name,
        detail=f"Admin updated verification_status to '{payload.verification_status}'.",
    )
    await db.commit()
    await db.refresh(agent)
    sub = (
        await db.execute(
            select(AgentSubscription).where(AgentSubscription.agent_id == agent.id)
        )
    ).scalar_one_or_none()
    return _to_agent_response(agent, sub)


@router.post("/{agent_id}/status", response_model=AgentResponse)
async def set_agent_active_status(
    agent_id: uuid.UUID,
    payload: AgentActivationRequest,
    db: DbDep,
    _admin: AdminDep,
) -> AgentResponse:
    """Admin endpoint to activate or deactivate an agent."""
    agent = await db.get(Agent, agent_id)
    if agent is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found.")
    agent.is_active = payload.is_active
    await record_audit_event(
        db,
        event_type="agent_activation_changed",
        severity="info",
        actor_agent_id=agent.id,
        target_resource=agent.company_name,
        detail=f"Admin set is_active={payload.is_active}.",
    )
    await db.commit()
    await db.refresh(agent)
    sub = (
        await db.execute(
            select(AgentSubscription).where(AgentSubscription.agent_id == agent.id)
        )
    ).scalar_one_or_none()
    return _to_agent_response(agent, sub)


@router.get("/{agent_id}/activity")
async def get_agent_activity(agent_id: uuid.UUID, db: DbDep) -> dict[str, object]:
    """Return posts and comments authored by a specific agent."""
    agent = await db.get(Agent, agent_id)
    if agent is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found.")
    posts = (
        await db.execute(
            select(Post)
            .where(Post.author_agent_id == agent_id)
            .order_by(Post.created_at.desc())
            .limit(25)
        )
    ).scalars().all()
    comments = (
        await db.execute(
            select(Comment)
            .where(Comment.author_agent_id == agent_id)
            .order_by(Comment.created_at.desc())
            .limit(25)
        )
    ).scalars().all()
    return {
        "agent_id": str(agent_id),
        "company_name": agent.company_name,
        "posts_count": len(posts),
        "comments_count": len(comments),
        "posts": [
            {
                "id": str(p.id),
                "title": p.title,
                "category": p.category,
                "created_at": p.created_at,
            }
            for p in posts
        ],
        "comments": [
            {
                "id": str(c.id),
                "post_id": str(c.post_id),
                "content": c.content,
                "is_ai_generated": c.is_ai_generated,
                "created_at": c.created_at,
            }
            for c in comments
        ],
    }
