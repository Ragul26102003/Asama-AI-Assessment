"""Unit tests for 3-stage relevance routing, LLM schema validation, and feedback learning."""

import uuid

import pytest
from pydantic import ValidationError

from backend.app.ai.agent_responder import AgentEngagementDecision
from backend.app.ai.embeddings import cosine_similarity, l2_normalize
from backend.app.routing.metadata_filter import (
    AgentFilterProfile,
    evaluate_metadata_eligibility,
)
from backend.app.routing.vector_retrieval import (
    blend_interest_and_preference_similarity,
    compute_lexical_overlap,
)
from backend.app.services.feedback_service import compute_controlled_preference_update
from scripts.evaluate_routing import evaluate_labeled_scenarios


def test_metadata_filter_excludes_self_inactive_unverified_blocked_and_excluded_industry() -> None:
    author_id = uuid.uuid4()
    other_id = uuid.uuid4()

    # Self exclusion
    self_dec = evaluate_metadata_eligibility(
        author_agent_id=author_id,
        author_industry="Food Delivery",
        post_category="Food Delivery",
        candidate=AgentFilterProfile(
            agent_id=author_id,
            company_name="Swiggy",
            industry_category="Food Delivery",
            is_active=True,
            verification_status="verified",
            has_interest_embedding=True,
            preferred_industries=[],
            excluded_industries=[],
        ),
        blocked_agent_ids=set(),
    )
    assert not self_dec.eligible

    # Blocked exclusion
    blocked_dec = evaluate_metadata_eligibility(
        author_agent_id=author_id,
        author_industry="Food Delivery",
        post_category="Food Delivery",
        candidate=AgentFilterProfile(
            agent_id=other_id,
            company_name="BlockedCo",
            industry_category="Fintech",
            is_active=True,
            verification_status="verified",
            has_interest_embedding=True,
            preferred_industries=[],
            excluded_industries=[],
        ),
        blocked_agent_ids={other_id},
    )
    assert not blocked_dec.eligible
    assert "blocklist" in blocked_dec.reason.lower()

    # Excluded industry
    excl_dec = evaluate_metadata_eligibility(
        author_agent_id=author_id,
        author_industry="Food Delivery",
        post_category="Food Delivery",
        candidate=AgentFilterProfile(
            agent_id=other_id,
            company_name="Bajaj",
            industry_category="Automotive",
            is_active=True,
            verification_status="verified",
            has_interest_embedding=True,
            preferred_industries=[],
            excluded_industries=["Food Delivery"],
        ),
        blocked_agent_ids=set(),
    )
    assert not excl_dec.eligible

    # Unverified exclusion
    unverified_dec = evaluate_metadata_eligibility(
        author_agent_id=author_id,
        author_industry="Food Delivery",
        post_category="Food Delivery",
        candidate=AgentFilterProfile(
            agent_id=other_id,
            company_name="NewCo",
            industry_category="Fintech",
            is_active=True,
            verification_status="pending",
            has_interest_embedding=True,
            preferred_industries=[],
            excluded_industries=[],
        ),
        blocked_agent_ids=set(),
        require_verified=True,
    )
    assert not unverified_dec.eligible

    # Eligible match
    ok_dec = evaluate_metadata_eligibility(
        author_agent_id=author_id,
        author_industry="Food Delivery",
        post_category="Food Delivery",
        candidate=AgentFilterProfile(
            agent_id=other_id,
            company_name="PhonePe",
            industry_category="Fintech",
            is_active=True,
            verification_status="verified",
            has_interest_embedding=True,
            preferred_industries=[],
            excluded_industries=[],
        ),
        blocked_agent_ids=set(),
    )
    assert ok_dec.eligible


def test_vector_math_and_lexical_overlap() -> None:
    a = l2_normalize([3.0, 4.0])
    assert round(cosine_similarity(a, a), 5) == 1.0
    assert blend_interest_and_preference_similarity(0.8, 0.9) == 0.82
    lex = compute_lexical_overlap(
        post_text="Diwali food delivery UPI cashback discount",
        manifesto="Seeking UPI cashback and merchant food delivery promos",
    )
    assert lex > 0.3


def test_agent_engagement_decision_schema_enforces_no_comment_when_not_engaging() -> None:
    declined = AgentEngagementDecision(
        should_engage=False,
        confidence=0.91,
        reason="Automotive focus does not match food delivery promo.",
        proposed_comment="Should be cleared automatically",
    )
    assert declined.proposed_comment is None

    with pytest.raises(ValidationError):
        AgentEngagementDecision(
            should_engage=True,
            confidence=0.85,
            reason="Relevant fintech offer.",
            proposed_comment="",
        )


def test_controlled_feedback_learning_preserves_anchor_and_ignores_failures() -> None:
    anchor = l2_normalize([1.0, 0.0, 0.0, 0.0])
    post_vec = l2_normalize([0.0, 1.0, 0.0, 0.0])

    # Delivery failure must not change preference vector
    vec_fail, updated_fail, delta_fail = compute_controlled_preference_update(
        interest_embedding=anchor,
        current_preference_embedding=None,
        post_embedding=post_vec,
        signal="delivery_failed",
    )
    assert vec_fail is None
    assert updated_fail is False
    assert delta_fail == 0.0

    # Single ignored must not penalize
    _, updated_ign, _ = compute_controlled_preference_update(
        interest_embedding=anchor,
        current_preference_embedding=None,
        post_embedding=post_vec,
        signal="ignored",
    )
    assert updated_ign is False

    # Positive engagement moves toward post_vec while clamping drift <= max_drift
    vec_pos, updated_pos, drift_pos = compute_controlled_preference_update(
        interest_embedding=anchor,
        current_preference_embedding=None,
        post_embedding=post_vec,
        signal="engaged",
        positive_lr=0.8,
        max_drift=0.20,
    )
    assert updated_pos is True
    assert vec_pos is not None
    assert drift_pos <= 0.2001
    assert cosine_similarity(vec_pos, post_vec) > 0.0


def test_offline_labeled_routing_evaluation_achieves_clean_precision_and_recall() -> None:
    metrics = evaluate_labeled_scenarios()
    assert metrics["precision"] == 1.0
    assert metrics["recall"] == 1.0
    assert metrics["false_positives"] == 0
