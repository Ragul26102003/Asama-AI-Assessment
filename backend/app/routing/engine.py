"""Three-stage intelligent relevance routing orchestrator."""

import time
import uuid
from dataclasses import dataclass

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.ai.embeddings import BaseEmbeddingProvider, ConfiguredEmbeddingProvider
from backend.app.ai.reranker import (
    BaseReranker,
    ConfiguredReranker,
    RerankCandidate,
    RerankOutput,
)
from backend.app.core.config.settings import Settings
from backend.app.models.entities import (
    Agent,
    AgentBlocklist,
    AgentSubscription,
    Notification,
    OutboxEvent,
    Post,
    RoutingLog,
    utcnow,
)
from backend.app.routing.metadata_filter import (
    AgentFilterProfile,
    evaluate_metadata_eligibility,
)
from backend.app.routing.vector_retrieval import retrieve_pgvector_candidates


@dataclass(slots=True)
class RoutingSummary:
    """Structured outcome of a single post routing run."""

    post_id: uuid.UUID
    total_agents: int
    metadata_eligible_count: int
    vector_candidates_count: int
    selected_recipients_count: int
    selected_agent_ids: list[uuid.UUID]
    total_latency_ms: float
    skipped_reason: str | None = None


async def route_post(
    db: AsyncSession,
    *,
    post: Post,
    settings: Settings,
    embedding_provider: BaseEmbeddingProvider | None = None,
    reranker: BaseReranker | None = None,
) -> RoutingSummary:
    """Execute Stage 1 (SQL filter), Stage 2 (pgvector HNSW), and Stage 3 (rerank + select)."""
    started = time.perf_counter()

    # Guard: do not route moderated/rejected or expired posts.
    if post.moderation_status != "approved":
        return RoutingSummary(
            post_id=post.id,
            total_agents=0,
            metadata_eligible_count=0,
            vector_candidates_count=0,
            selected_recipients_count=0,
            selected_agent_ids=[],
            total_latency_ms=0.0,
            skipped_reason=f"Post moderation_status is '{post.moderation_status}'.",
        )
    if post.expires_at is not None and post.expires_at <= utcnow():
        return RoutingSummary(
            post_id=post.id,
            total_agents=0,
            metadata_eligible_count=0,
            vector_candidates_count=0,
            selected_recipients_count=0,
            selected_agent_ids=[],
            total_latency_ms=0.0,
            skipped_reason="Post has expired.",
        )

    # Idempotency: if routing logs already exist for this post, return existing selection.
    existing_logs = (
        await db.execute(select(RoutingLog).where(RoutingLog.post_id == post.id))
    ).scalars().all()
    if existing_logs:
        selected_ids = [
            log.target_agent_id for log in existing_logs if log.routing_decision == "selected"
        ]
        return RoutingSummary(
            post_id=post.id,
            total_agents=len(existing_logs),
            metadata_eligible_count=sum(1 for l in existing_logs if l.metadata_eligible),
            vector_candidates_count=sum(
                1 for l in existing_logs if l.vector_similarity_score is not None
            ),
            selected_recipients_count=len(selected_ids),
            selected_agent_ids=selected_ids,
            total_latency_ms=0.0,
            skipped_reason="Idempotent skip: routing logs already persisted for post.",
        )

    author = await db.get(Agent, post.author_agent_id)
    if author is None:
        raise ValueError(f"Author agent '{post.author_agent_id}' not found.")

    # Ensure post has an embedding matching configured dimension.
    embedder = embedding_provider or ConfiguredEmbeddingProvider(settings)
    if post.post_embedding is None:
        post_text_for_embed = f"[{post.category}] {post.title}\n{post.content}"
        post.post_embedding = await embedder.embed_text(post_text_for_embed)

    # Load all agents + subscriptions + mutual blocklists for Stage 1 metadata filtering.
    agent_rows = (
        await db.execute(
            select(Agent, AgentSubscription).outerjoin(
                AgentSubscription, AgentSubscription.agent_id == Agent.id
            )
        )
    ).all()

    block_rows = (
        await db.execute(
            select(AgentBlocklist).where(
                or_(
                    AgentBlocklist.blocker_agent_id == author.id,
                    AgentBlocklist.blocked_agent_id == author.id,
                )
            )
        )
    ).scalars().all()

    blocked_ids: set[uuid.UUID] = set()
    for blk in block_rows:
        if blk.blocker_agent_id == author.id:
            blocked_ids.add(blk.blocked_agent_id)
        else:
            blocked_ids.add(blk.blocker_agent_id)

    # Also evaluate mutual blocks against any candidate -> author
    all_blocks = (await db.execute(select(AgentBlocklist))).scalars().all()
    for blk in all_blocks:
        if blk.blocked_agent_id == author.id:
            blocked_ids.add(blk.blocker_agent_id)
        if blk.blocker_agent_id == author.id:
            blocked_ids.add(blk.blocked_agent_id)

    eligible_ids: list[uuid.UUID] = []
    subscriptions_by_agent: dict[uuid.UUID, AgentSubscription | None] = {}
    stage1_decisions = {}

    for agent, sub in agent_rows:
        subscriptions_by_agent[agent.id] = sub
        profile = AgentFilterProfile(
            agent_id=agent.id,
            company_name=agent.company_name,
            industry_category=agent.industry_category,
            is_active=agent.is_active,
            verification_status=agent.verification_status,
            has_interest_embedding=agent.interest_embedding is not None,
            preferred_industries=sub.preferred_industries if sub else [],
            excluded_industries=sub.excluded_industries if sub else [],
        )
        decision = evaluate_metadata_eligibility(
            author_agent_id=author.id,
            author_industry=author.industry_category,
            post_category=post.category,
            candidate=profile,
            blocked_agent_ids=blocked_ids,
            require_verified=settings.require_verified_agents,
        )
        stage1_decisions[agent.id] = decision
        if decision.eligible:
            eligible_ids.append(agent.id)

    # Stage 2: Semantic vector retrieval via pgvector cosine distance (top 50)
    full_post_text = f"{post.title} {post.content} {post.category}"
    retrieved = await retrieve_pgvector_candidates(
        db,
        post_embedding=list(post.post_embedding),
        post_text=full_post_text,
        eligible_agent_ids=eligible_ids,
        top_k=settings.candidate_top_k,
    )
    retrieved_map = {cand.agent_id: cand for cand in retrieved}

    # Stage 3: Rerank retrieved shortlist using Cohere / OpenRouter / CrossEncoder
    rerank_engine = reranker or ConfiguredReranker(settings)
    rerank_inputs = [
        RerankCandidate(
            agent_id=c.agent_id,
            company_name=c.company_name,
            industry_category=c.industry_category,
            interest_manifesto=c.interest_manifesto,
            vector_similarity=c.vector_similarity,
            lexical_score=c.lexical_score,
        )
        for c in retrieved
    ]
    rerank_outputs: list[RerankOutput] = await rerank_engine.rerank(
        post_title=post.title,
        post_content=post.content,
        post_category=post.category,
        candidates=rerank_inputs,
    )
    rerank_map = {out.agent_id: out for out in rerank_outputs}

    # Rank by final_relevance_score and enforce threshold (0.75) + recipient cap (5)
    ranked_outputs = sorted(
        rerank_outputs,
        key=lambda item: item.final_relevance_score,
        reverse=True,
    )

    selected_ids: list[uuid.UUID] = []
    selected_set: set[uuid.UUID] = set()
    for item in ranked_outputs:
        sub = subscriptions_by_agent.get(item.agent_id)
        agent_min_rel = (
            float(sub.notification_preferences.get("min_relevance", settings.relevance_threshold))
            if sub and sub.notification_preferences
            else settings.relevance_threshold
        )
        effective_threshold = max(settings.relevance_threshold, agent_min_rel)
        if (
            item.final_relevance_score >= effective_threshold
            and len(selected_ids) < settings.max_notification_recipients
        ):
            selected_ids.append(item.agent_id)
            selected_set.add(item.agent_id)

    total_latency_ms = round((time.perf_counter() - started) * 1000, 2)

    # Persist RoutingLog for every evaluated agent + Notification & OutboxEvent for selected ones
    for agent, _ in agent_rows:
        s1 = stage1_decisions[agent.id]
        if not s1.eligible:
            db.add(
                RoutingLog(
                    post_id=post.id,
                    target_agent_id=agent.id,
                    metadata_eligible=False,
                    routing_decision="rejected_metadata",
                    decision_reason=s1.reason,
                    notification_status="skipped",
                    processing_latency_ms=total_latency_ms,
                )
            )
            continue

        cand = retrieved_map.get(agent.id)
        if cand is None:
            db.add(
                RoutingLog(
                    post_id=post.id,
                    target_agent_id=agent.id,
                    metadata_eligible=True,
                    routing_decision="rejected_similarity",
                    decision_reason=f"Not within Stage 2 top-{settings.candidate_top_k} semantic candidates.",
                    notification_status="skipped",
                    processing_latency_ms=total_latency_ms,
                )
            )
            continue

        rr = rerank_map.get(agent.id)
        rerank_score = rr.reranking_score if rr else 0.0
        final_score = rr.final_relevance_score if rr else cand.vector_similarity
        reason = rr.reason if rr else "No reranker output."

        if agent.id in selected_set:
            log_entry = RoutingLog(
                post_id=post.id,
                target_agent_id=agent.id,
                metadata_eligible=True,
                vector_similarity_score=cand.vector_similarity,
                lexical_score=cand.lexical_score,
                reranking_score=rerank_score,
                final_relevance_score=final_score,
                routing_decision="selected",
                decision_reason=reason,
                notification_status="pending",
                processing_latency_ms=total_latency_ms,
            )
            db.add(log_entry)
            await db.flush()

            notif = Notification(
                post_id=post.id,
                recipient_agent_id=agent.id,
                routing_log_id=log_entry.id,
                relevance_score=final_score,
                reason=reason,
                status="pending",
                idempotency_key=f"{post.id}:{agent.id}",
            )
            db.add(notif)
            await db.flush()

            db.add(
                OutboxEvent(
                    event_type="notification.dispatch",
                    aggregate_id=notif.id,
                    payload={
                        "notification_id": str(notif.id),
                        "post_id": str(post.id),
                        "recipient_agent_id": str(agent.id),
                        "relevance_score": final_score,
                    },
                )
            )
        else:
            sub = subscriptions_by_agent.get(agent.id)
            agent_min_rel = (
                float(sub.notification_preferences.get("min_relevance", settings.relevance_threshold))
                if sub and sub.notification_preferences
                else settings.relevance_threshold
            )
            effective_threshold = max(settings.relevance_threshold, agent_min_rel)
            if final_score >= effective_threshold:
                decision_label = "rejected_cap"
                full_reason = (
                    f"Exceeded max recipient cap ({settings.max_notification_recipients}); "
                    f"{reason}"
                )
            else:
                decision_label = "rejected_threshold"
                full_reason = (
                    f"Below relevance threshold ({effective_threshold:.2f}); {reason}"
                )
            db.add(
                RoutingLog(
                    post_id=post.id,
                    target_agent_id=agent.id,
                    metadata_eligible=True,
                    vector_similarity_score=cand.vector_similarity,
                    lexical_score=cand.lexical_score,
                    reranking_score=rerank_score,
                    final_relevance_score=final_score,
                    routing_decision=decision_label,
                    decision_reason=full_reason,
                    notification_status="skipped",
                    processing_latency_ms=total_latency_ms,
                )
            )

    await db.commit()
    return RoutingSummary(
        post_id=post.id,
        total_agents=len(agent_rows),
        metadata_eligible_count=len(eligible_ids),
        vector_candidates_count=len(retrieved),
        selected_recipients_count=len(selected_ids),
        selected_agent_ids=selected_ids,
        total_latency_ms=total_latency_ms,
    )
