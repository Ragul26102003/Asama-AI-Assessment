"""Notification delivery service with HMAC-SHA256 webhooks, retries, and circuit breaker."""

import asyncio
import json
import time
import uuid
from collections import defaultdict
from urllib.parse import urlparse

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.config.settings import Settings
from backend.app.core.security.webhooks import sign_webhook_payload, validate_webhook_url
from backend.app.models.entities import (
    Agent,
    AgentSubscription,
    Notification,
    Post,
    RoutingLog,
    WebhookDeliveryAttempt,
    utcnow,
)
from backend.app.services.audit_service import record_audit_event


class HostCircuitBreaker:
    """In-memory per-host circuit breaker isolating failing webhook endpoints."""

    def __init__(self, failure_threshold: int = 3, reset_seconds: float = 60.0) -> None:
        self.failure_threshold = failure_threshold
        self.reset_seconds = reset_seconds
        self._failures: dict[str, int] = defaultdict(int)
        self._open_until: dict[str, float] = {}

    def is_open(self, host: str) -> bool:
        deadline = self._open_until.get(host)
        if deadline is None:
            return False
        if time.monotonic() >= deadline:
            del self._open_until[host]
            self._failures[host] = 0
            return False
        return True

    def record_success(self, host: str) -> None:
        self._failures[host] = 0
        self._open_until.pop(host, None)

    def record_failure(self, host: str) -> None:
        self._failures[host] += 1
        if self._failures[host] >= self.failure_threshold:
            self._open_until[host] = time.monotonic() + self.reset_seconds


_circuit_breaker = HostCircuitBreaker()


def get_circuit_breaker() -> HostCircuitBreaker:
    """Return shared circuit breaker instance."""
    return _circuit_breaker


async def deliver_notification(
    db: AsyncSession,
    *,
    notification_id: uuid.UUID,
    settings: Settings,
    http_client: httpx.AsyncClient | None = None,
    backoff_base_seconds: float = 0.25,
) -> Notification | None:
    """Deliver a notification to an agent inbox and optionally via signed webhook."""
    notif = await db.get(Notification, notification_id)
    if notif is None:
        return None
    if notif.status == "delivered":
        return notif

    agent = await db.get(Agent, notif.recipient_agent_id)
    post = await db.get(Post, notif.post_id)
    if agent is None or post is None:
        notif.status = "failed"
        await db.commit()
        return notif

    author = await db.get(Agent, post.author_agent_id)
    subscription = (
        await db.execute(
            select(AgentSubscription).where(AgentSubscription.agent_id == agent.id)
        )
    ).scalar_one_or_none()
    webhook_enabled = True
    if subscription and subscription.notification_preferences:
        webhook_enabled = bool(subscription.notification_preferences.get("webhook_enabled", True))

    # In-app inbox only if no webhook URL configured or disabled
    if not agent.webhook_url or not webhook_enabled:
        notif.status = "delivered"
        notif.delivered_at = utcnow()
        if notif.routing_log_id:
            log = await db.get(RoutingLog, notif.routing_log_id)
            if log:
                log.notification_status = "notified"
        await db.commit()
        return notif

    # SSRF validation before making any outbound connection
    allowed_url, url_reason = validate_webhook_url(
        agent.webhook_url,
        allow_local_dev=settings.allow_local_dev_webhooks,
    )
    timestamp_str = str(int(time.time()))
    payload_dict = {
        "event": "opportunity.notification",
        "notification_id": str(notif.id),
        "post_id": str(post.id),
        "recipient_agent_id": str(agent.id),
        "author_company": author.company_name if author else "Unknown",
        "category": post.category,
        "title": post.title,
        "content": post.content,
        "relevance_score": notif.relevance_score,
        "reason": notif.reason,
        "timestamp": timestamp_str,
    }
    body_bytes = json.dumps(payload_dict, separators=(",", ":"), sort_keys=True).encode("utf-8")
    signature = sign_webhook_payload(settings.webhook_signing_secret, timestamp_str, body_bytes)

    if not allowed_url:
        db.add(
            WebhookDeliveryAttempt(
                notification_id=notif.id,
                attempt_number=1,
                target_url=agent.webhook_url,
                request_timestamp=timestamp_str,
                signature_header=signature,
                status="blocked_ssrf",
                error_detail=url_reason,
            )
        )
        await record_audit_event(
            db,
            event_type="ssrf_blocked",
            severity="high",
            actor_agent_id=agent.id,
            target_resource=agent.webhook_url,
            detail=url_reason,
        )
        notif.status = "failed"
        if notif.routing_log_id:
            log = await db.get(RoutingLog, notif.routing_log_id)
            if log:
                log.notification_status = "failed"
        await db.commit()
        return notif

    host = urlparse(agent.webhook_url).hostname or agent.webhook_url
    if _circuit_breaker.is_open(host):
        db.add(
            WebhookDeliveryAttempt(
                notification_id=notif.id,
                attempt_number=1,
                target_url=agent.webhook_url,
                request_timestamp=timestamp_str,
                signature_header=signature,
                status="circuit_open",
                error_detail=f"Circuit breaker open for host '{host}'.",
            )
        )
        notif.status = "failed"
        await db.commit()
        return notif

    headers = {
        "Content-Type": "application/json",
        "X-Asama-Signature": signature,
        "X-Asama-Timestamp": timestamp_str,
        "X-Asama-Delivery-Id": str(notif.id),
    }

    owns_client = http_client is None
    client = http_client or httpx.AsyncClient(
        timeout=settings.webhook_timeout_seconds,
        follow_redirects=False,
    )
    delivered = False
    try:
        max_attempts = max(1, settings.webhook_max_retries)
        for attempt in range(1, max_attempts + 1):
            start = time.perf_counter()
            try:
                response = await client.post(agent.webhook_url, content=body_bytes, headers=headers)
                latency_ms = round((time.perf_counter() - start) * 1000, 2)
                if 200 <= response.status_code < 300:
                    db.add(
                        WebhookDeliveryAttempt(
                            notification_id=notif.id,
                            attempt_number=attempt,
                            target_url=agent.webhook_url,
                            request_timestamp=timestamp_str,
                            signature_header=signature,
                            http_status=response.status_code,
                            status="succeeded",
                            response_excerpt=response.text[:300],
                            latency_ms=latency_ms,
                        )
                    )
                    _circuit_breaker.record_success(host)
                    delivered = True
                    break

                # Redirects rejected explicitly to guard against SSRF redirect chains
                err_status = (
                    "blocked_ssrf"
                    if 300 <= response.status_code < 400
                    else "failed"
                )
                db.add(
                    WebhookDeliveryAttempt(
                        notification_id=notif.id,
                        attempt_number=attempt,
                        target_url=agent.webhook_url,
                        request_timestamp=timestamp_str,
                        signature_header=signature,
                        http_status=response.status_code,
                        status=err_status,
                        error_detail=f"HTTP {response.status_code}: {response.text[:200]}",
                        latency_ms=latency_ms,
                    )
                )
                _circuit_breaker.record_failure(host)
                if err_status == "blocked_ssrf":
                    break
            except httpx.TimeoutException as exc:
                latency_ms = round((time.perf_counter() - start) * 1000, 2)
                db.add(
                    WebhookDeliveryAttempt(
                        notification_id=notif.id,
                        attempt_number=attempt,
                        target_url=agent.webhook_url,
                        request_timestamp=timestamp_str,
                        signature_header=signature,
                        status="timeout",
                        error_detail=str(exc),
                        latency_ms=latency_ms,
                    )
                )
                _circuit_breaker.record_failure(host)
            except httpx.HTTPError as exc:
                latency_ms = round((time.perf_counter() - start) * 1000, 2)
                db.add(
                    WebhookDeliveryAttempt(
                        notification_id=notif.id,
                        attempt_number=attempt,
                        target_url=agent.webhook_url,
                        request_timestamp=timestamp_str,
                        signature_header=signature,
                        status="failed",
                        error_detail=str(exc),
                        latency_ms=latency_ms,
                    )
                )
                _circuit_breaker.record_failure(host)

            if attempt < max_attempts and backoff_base_seconds > 0:
                await asyncio.sleep(backoff_base_seconds * (2 ** (attempt - 1)))
    finally:
        if owns_client:
            await client.aclose()

    notif.status = "delivered" if delivered else "failed"
    if delivered:
        notif.delivered_at = utcnow()
    if notif.routing_log_id:
        log = await db.get(RoutingLog, notif.routing_log_id)
        if log:
            log.notification_status = "notified" if delivered else "failed"

    await db.commit()
    return notif
