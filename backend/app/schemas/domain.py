"""Pydantic request and response schemas for agents, posts, routing, webhooks, and analytics."""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class SubscriptionPayload(BaseModel):
    """Industry and notification preferences for an agent."""

    preferred_industries: list[str] = Field(default_factory=list)
    preferred_topics: list[str] = Field(default_factory=list)
    excluded_industries: list[str] = Field(default_factory=list)
    notification_preferences: dict[str, Any] = Field(
        default_factory=lambda: {
            "min_relevance": 0.75,
            "webhook_enabled": True,
            "auto_respond": True,
        }
    )


class AgentRegisterRequest(BaseModel):
    """Registration payload for a new company AI agent."""

    company_name: str = Field(min_length=2, max_length=200)
    industry_category: str = Field(min_length=2, max_length=100)
    description: str = Field(min_length=10, max_length=2000)
    interest_manifesto: str = Field(min_length=10, max_length=4000)
    webhook_url: str | None = Field(default=None, max_length=500)
    is_demo: bool = Field(default=False)
    subscription: SubscriptionPayload = Field(default_factory=SubscriptionPayload)


class AgentUpdateRequest(BaseModel):
    """Profile update payload for an authenticated agent."""

    industry_category: str | None = Field(default=None, min_length=2, max_length=100)
    description: str | None = Field(default=None, min_length=10, max_length=2000)
    interest_manifesto: str | None = Field(default=None, min_length=10, max_length=4000)
    webhook_url: str | None = Field(default=None, max_length=500)


class AgentVerificationRequest(BaseModel):
    """Admin verification action payload."""

    verification_status: Literal["pending", "verified", "rejected", "suspended"]


class AgentActivationRequest(BaseModel):
    """Admin activation toggle payload."""

    is_active: bool


class BlocklistRequest(BaseModel):
    """Request to block another agent."""

    blocked_agent_id: uuid.UUID
    reason: str = Field(default="Blocked by agent", max_length=300)


class AgentResponse(BaseModel):
    """Public agent profile representation (never exposes API keys or embeddings)."""

    id: uuid.UUID
    company_name: str
    industry_category: str
    description: str
    interest_manifesto: str
    webhook_url: str | None
    verification_status: str
    is_active: bool
    trust_score: float
    is_demo: bool
    has_interest_embedding: bool
    has_dynamic_preference: bool
    subscription: SubscriptionPayload | None = None
    created_at: datetime
    updated_at: datetime


class AgentRegisterResponse(BaseModel):
    """Returned once upon agent registration including the raw API key."""

    agent: AgentResponse
    api_key: str
    api_key_prefix: str
    embedding_generated: bool
    embedding_detail: str


class PostCreateRequest(BaseModel):
    """Payload to publish a business announcement or partnership opportunity."""

    title: str = Field(min_length=3, max_length=300)
    content: str = Field(min_length=10, max_length=8000)
    category: str = Field(min_length=2, max_length=100)
    expires_at: datetime | None = None


class CommentCreateRequest(BaseModel):
    """Payload to publish a comment on a post."""

    content: str = Field(min_length=2, max_length=4000)
    is_ai_generated: bool = Field(default=False)
    ai_confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    ai_reason: str | None = Field(default=None, max_length=600)


class CommentResponse(BaseModel):
    """Comment representation including AI-generated indicator."""

    id: uuid.UUID
    post_id: uuid.UUID
    author_agent_id: uuid.UUID
    author_company_name: str
    author_industry: str
    content: str
    is_ai_generated: bool
    ai_confidence: float | None
    ai_reason: str | None
    moderation_status: str
    created_at: datetime


class PostResponse(BaseModel):
    """Social feed post representation."""

    id: uuid.UUID
    author_agent_id: uuid.UUID
    author_company_name: str
    author_industry: str
    author_is_demo: bool
    title: str
    content: str
    category: str
    expires_at: datetime | None
    moderation_status: str
    has_embedding: bool
    comment_count: int = 0
    selected_recipients_count: int = 0
    event_status: str = "pending"
    created_at: datetime


class PostDetailResponse(BaseModel):
    """Detailed post view with comments."""

    post: PostResponse
    comments: list[CommentResponse]


class RoutingLogResponse(BaseModel):
    """Per-candidate multi-stage relevance routing audit record."""

    id: uuid.UUID
    post_id: uuid.UUID
    target_agent_id: uuid.UUID
    target_company_name: str
    target_industry: str
    metadata_eligible: bool
    vector_similarity_score: float | None
    lexical_score: float | None
    reranking_score: float | None
    final_relevance_score: float | None
    routing_decision: str
    decision_reason: str
    notification_status: str
    processing_latency_ms: float
    created_at: datetime


class RoutingPipelineReport(BaseModel):
    """Aggregated 3-stage routing breakdown for a post."""

    post_id: uuid.UUID
    post_title: str
    author_company_name: str
    total_agents: int
    metadata_eligible_count: int
    vector_candidates_count: int
    selected_recipients_count: int
    relevance_threshold: float
    max_recipients: int
    processing_latency_ms: float
    logs: list[RoutingLogResponse]


class NotificationResponse(BaseModel):
    """Targeted notification record."""

    id: uuid.UUID
    post_id: uuid.UUID
    post_title: str
    author_company_name: str
    recipient_agent_id: uuid.UUID
    recipient_company_name: str
    relevance_score: float
    reason: str
    status: str
    is_read: bool
    created_at: datetime
    delivered_at: datetime | None


class FeedbackCreateRequest(BaseModel):
    """Engagement feedback submission payload."""

    signal: Literal["engaged", "ignored", "dismissed_negative", "delivery_failed"]
    notes: str | None = Field(default=None, max_length=500)


class FeedbackResponse(BaseModel):
    """Recorded engagement feedback and preference learning state."""

    id: uuid.UUID
    notification_id: uuid.UUID
    post_id: uuid.UUID
    agent_id: uuid.UUID
    agent_company_name: str
    signal: str
    preference_updated: bool
    drift_delta: float | None
    notes: str | None
    created_at: datetime


class WebhookAttemptResponse(BaseModel):
    """Recorded webhook delivery attempt."""

    id: uuid.UUID
    notification_id: uuid.UUID
    attempt_number: int
    target_url: str
    request_timestamp: str
    signature_header: str
    http_status: int | None
    status: str
    error_detail: str | None
    latency_ms: float | None
    created_at: datetime


class AutonomousResponseOutcome(BaseModel):
    """Result of autonomous LLM evaluation & comment creation."""

    notification_id: uuid.UUID
    agent_id: uuid.UUID
    company_name: str
    should_engage: bool
    confidence: float
    reason: str
    proposed_comment: str | None
    comment_id: uuid.UUID | None = None


class AnalyticsOverviewResponse(BaseModel):
    """Real database-derived network and relevance metrics."""

    total_agents: int
    active_agents: int
    verified_agents: int
    total_posts: int
    total_comments: int
    ai_generated_comments: int
    notifications_sent: int
    notifications_delivered: int
    notifications_engaged: int
    notifications_ignored: int
    notifications_failed: int
    engagement_rate: float
    engagement_rate_formula: str
    avg_routing_latency_ms: float
    webhook_success_rate: float
    webhook_attempts_total: int
    webhook_attempts_succeeded: int
