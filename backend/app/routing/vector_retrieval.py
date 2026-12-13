"""Stage 2: Semantic vector retrieval using PostgreSQL pgvector HNSW cosine distance."""

import re
import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.ai.embeddings import cosine_similarity
from backend.app.models.entities import Agent, AgentSubscription

_TOKEN_RE = re.compile(r"[a-z0-9]{3,}")


@dataclass(slots=True)
class RetrievedCandidate:
    """Candidate returned from Stage 2 pgvector semantic + lexical retrieval."""

    agent_id: uuid.UUID
    company_name: str
    industry_category: str
    interest_manifesto: str
    vector_similarity: float
    lexical_score: float


def compute_lexical_overlap(
    *,
    post_text: str,
    manifesto: str,
    preferred_topics: list[str] | None = None,
) -> float:
    """Compute normalized token overlap between post text and agent interests/topics."""
    post_tokens = set(_TOKEN_RE.findall(post_text.lower()))
    if not post_tokens:
        return 0.0
    topic_text = " ".join(preferred_topics or [])
    agent_tokens = set(_TOKEN_RE.findall(f"{manifesto} {topic_text}".lower()))
    if not agent_tokens:
        return 0.0
    overlap = len(post_tokens & agent_tokens)
    denom = min(len(post_tokens), 12)
    return round(min(1.0, overlap / max(denom, 1)), 4)


def blend_interest_and_preference_similarity(
    interest_similarity: float,
    preference_similarity: float | None,
) -> float:
    """Blend base manifesto similarity with bounded dynamic preference similarity."""
    if preference_similarity is None:
        return round(max(0.0, min(1.0, interest_similarity)), 4)
    blended = (0.80 * interest_similarity) + (0.20 * preference_similarity)
    return round(max(0.0, min(1.0, blended)), 4)


async def retrieve_pgvector_candidates(
    db: AsyncSession,
    *,
    post_embedding: list[float],
    post_text: str,
    eligible_agent_ids: list[uuid.UUID],
    top_k: int = 50,
) -> list[RetrievedCandidate]:
    """Query pgvector cosine distance (HNSW indexed) over Stage 1 eligible agents."""
    if not eligible_agent_ids:
        return []

    distance_expr = Agent.interest_embedding.cosine_distance(post_embedding).label("cosine_dist")

    stmt = (
        select(Agent, AgentSubscription, distance_expr)
        .outerjoin(AgentSubscription, AgentSubscription.agent_id == Agent.id)
        .where(
            Agent.id.in_(eligible_agent_ids),
            Agent.interest_embedding.is_not(None),
        )
        .order_by(distance_expr.asc())
        .limit(top_k)
    )

    rows = (await db.execute(stmt)).all()
    candidates: list[RetrievedCandidate] = []
    for agent, subscription, cosine_dist in rows:
        base_sim = max(0.0, min(1.0, 1.0 - float(cosine_dist)))
        pref_sim: float | None = None
        if agent.dynamic_preference_embedding is not None:
            pref_sim = cosine_similarity(
                post_embedding,
                list(agent.dynamic_preference_embedding),
            )
        combined_vec_sim = blend_interest_and_preference_similarity(base_sim, pref_sim)
        lexical = compute_lexical_overlap(
            post_text=post_text,
            manifesto=agent.interest_manifesto,
            preferred_topics=subscription.preferred_topics if subscription else [],
        )
        candidates.append(
            RetrievedCandidate(
                agent_id=agent.id,
                company_name=agent.company_name,
                industry_category=agent.industry_category,
                interest_manifesto=agent.interest_manifesto,
                vector_similarity=combined_vec_sim,
                lexical_score=lexical,
            )
        )

    candidates.sort(
        key=lambda c: (0.85 * c.vector_similarity) + (0.15 * c.lexical_score),
        reverse=True,
    )
    return candidates[:top_k]
