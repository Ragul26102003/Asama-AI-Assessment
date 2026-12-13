"""Stage 1: SQL metadata filtering for relevance routing."""

import uuid
from dataclasses import dataclass


@dataclass(slots=True)
class AgentFilterProfile:
    """Lightweight agent + subscription projection evaluated in Stage 1."""

    agent_id: uuid.UUID
    company_name: str
    industry_category: str
    is_active: bool
    verification_status: str
    has_interest_embedding: bool
    preferred_industries: list[str]
    excluded_industries: list[str]


@dataclass(slots=True)
class MetadataFilterDecision:
    """Recorded Stage 1 eligibility decision for an agent."""

    agent_id: uuid.UUID
    eligible: bool
    reason: str


def evaluate_metadata_eligibility(
    *,
    author_agent_id: uuid.UUID,
    author_industry: str,
    post_category: str,
    candidate: AgentFilterProfile,
    blocked_agent_ids: set[uuid.UUID],
    require_verified: bool = True,
) -> MetadataFilterDecision:
    """Evaluate Stage 1 metadata rules deterministically and record the decision reason."""
    if candidate.agent_id == author_agent_id:
        return MetadataFilterDecision(
            agent_id=candidate.agent_id,
            eligible=False,
            reason="Excluded: publishing author cannot be routed their own post.",
        )

    if not candidate.is_active:
        return MetadataFilterDecision(
            agent_id=candidate.agent_id,
            eligible=False,
            reason="Excluded: agent account is inactive.",
        )

    if require_verified and candidate.verification_status != "verified":
        return MetadataFilterDecision(
            agent_id=candidate.agent_id,
            eligible=False,
            reason=f"Excluded: verification_status is '{candidate.verification_status}' (verified required).",
        )

    if candidate.agent_id in blocked_agent_ids:
        return MetadataFilterDecision(
            agent_id=candidate.agent_id,
            eligible=False,
            reason="Excluded: mutual or one-way agent blocklist rule active.",
        )

    excluded = {item.strip().lower() for item in candidate.excluded_industries if item.strip()}
    post_cat_norm = post_category.strip().lower()
    author_ind_norm = author_industry.strip().lower()
    if post_cat_norm in excluded or author_ind_norm in excluded:
        return MetadataFilterDecision(
            agent_id=candidate.agent_id,
            eligible=False,
            reason="Excluded: post category or author industry matches agent excluded_industries.",
        )

    preferred = {item.strip().lower() for item in candidate.preferred_industries if item.strip()}
    if preferred and post_cat_norm not in preferred and author_ind_norm not in preferred:
        return MetadataFilterDecision(
            agent_id=candidate.agent_id,
            eligible=False,
            reason="Excluded: subscription preferred_industries rule does not match post/author industry.",
        )

    if not candidate.has_interest_embedding:
        return MetadataFilterDecision(
            agent_id=candidate.agent_id,
            eligible=False,
            reason="Excluded: agent has no interest_embedding generated yet.",
        )

    return MetadataFilterDecision(
        agent_id=candidate.agent_id,
        eligible=True,
        reason="Passed Stage 1 SQL metadata eligibility checks.",
    )
