"""Closed-loop engagement feedback & controlled preference vector learning."""

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.ai.embeddings import cosine_similarity, l2_normalize
from backend.app.core.config.settings import Settings
from backend.app.models.entities import Agent, EngagementFeedback, Notification, Post

VALID_SIGNALS = {"engaged", "ignored", "dismissed_negative", "delivery_failed"}


def compute_controlled_preference_update(
    *,
    interest_embedding: list[float],
    current_preference_embedding: list[float] | None,
    post_embedding: list[float],
    signal: str,
    positive_lr: float = 0.15,
    negative_lr: float = 0.08,
    max_drift: float = 0.35,
    confirmed_negative_count: int = 0,
    negative_threshold: int = 2,
) -> tuple[list[float] | None, bool, float]:
    """Compute a bounded, normalized preference embedding update without drifting uncontrollably."""
    if signal in {"delivery_failed", "ignored"}:
        return current_preference_embedding, False, 0.0

    if signal == "dismissed_negative" and confirmed_negative_count < negative_threshold:
        return current_preference_embedding, False, 0.0

    base_vec = list(current_preference_embedding or interest_embedding)
    if len(base_vec) != len(post_embedding):
        return current_preference_embedding, False, 0.0

    if signal == "engaged":
        candidate = [
            b + (positive_lr * p)
            for b, p in zip(base_vec, post_embedding, strict=True)
        ]
    elif signal == "dismissed_negative":
        candidate = [
            b - (negative_lr * p)
            for b, p in zip(base_vec, post_embedding, strict=True)
        ]
    else:
        return current_preference_embedding, False, 0.0

    normalized = l2_normalize(candidate)
    # Enforce max cosine drift from the immutable base interest_embedding.
    sim_to_anchor = cosine_similarity(interest_embedding, normalized)
    drift = max(0.0, 1.0 - sim_to_anchor)
    if drift > max_drift and drift > 0:
        # Interpolate back toward anchor so drift stays bounded at max_drift
        keep_weight = max_drift / drift
        anchored = [
            ((1.0 - keep_weight) * a) + (keep_weight * n)
            for a, n in zip(interest_embedding, normalized, strict=True)
        ]
        normalized = l2_normalize(anchored)
        drift = round(max(0.0, 1.0 - cosine_similarity(interest_embedding, normalized)), 4)

    return normalized, True, round(drift, 4)


async def record_engagement_feedback(
    db: AsyncSession,
    *,
    notification: Notification,
    signal: str,
    settings: Settings,
    notes: str | None = None,
) -> EngagementFeedback:
    """Persist engagement feedback and apply controlled preference updates when appropriate."""
    if signal not in VALID_SIGNALS:
        raise ValueError(f"Unsupported feedback signal '{signal}'.")

    existing = (
        await db.execute(
            select(EngagementFeedback).where(
                EngagementFeedback.notification_id == notification.id
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing

    agent = await db.get(Agent, notification.recipient_agent_id)
    post = await db.get(Post, notification.post_id)

    negative_count = 0
    if signal == "dismissed_negative" and agent is not None:
        negative_count = (
            await db.execute(
                select(func.count(EngagementFeedback.id)).where(
                    EngagementFeedback.agent_id == agent.id,
                    EngagementFeedback.signal == "dismissed_negative",
                )
            )
        ).scalar_one() + 1

    pref_updated = False
    drift_delta = 0.0
    if (
        agent is not None
        and post is not None
        and agent.interest_embedding is not None
        and post.post_embedding is not None
    ):
        new_vec, pref_updated, drift_delta = compute_controlled_preference_update(
            interest_embedding=list(agent.interest_embedding),
            current_preference_embedding=(
                list(agent.dynamic_preference_embedding)
                if agent.dynamic_preference_embedding is not None
                else None
            ),
            post_embedding=list(post.post_embedding),
            signal=signal,
            positive_lr=settings.feedback_positive_lr,
            negative_lr=settings.feedback_negative_lr,
            max_drift=settings.feedback_max_drift,
            confirmed_negative_count=negative_count,
            negative_threshold=settings.feedback_negative_threshold,
        )
        if pref_updated and new_vec is not None:
            agent.dynamic_preference_embedding = new_vec

    if signal == "engaged":
        notification.status = "acknowledged"
        notification.is_read = True
    elif signal in {"ignored", "dismissed_negative"}:
        notification.status = "ignored"
        notification.is_read = True

    feedback = EngagementFeedback(
        notification_id=notification.id,
        post_id=notification.post_id,
        agent_id=notification.recipient_agent_id,
        signal=signal,
        preference_updated=pref_updated,
        drift_delta=drift_delta,
        notes=notes,
    )
    db.add(feedback)
    await db.commit()
    await db.refresh(feedback)
    return feedback
