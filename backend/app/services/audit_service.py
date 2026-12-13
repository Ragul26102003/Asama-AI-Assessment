"""Security audit logging helper."""

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.models.entities import SecurityAuditLog


async def record_audit_event(
    db: AsyncSession,
    *,
    event_type: str,
    detail: str,
    severity: str = "info",
    actor_agent_id: uuid.UUID | None = None,
    target_resource: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> SecurityAuditLog:
    """Persist a security or moderation audit log entry."""
    entry = SecurityAuditLog(
        event_type=event_type,
        actor_agent_id=actor_agent_id,
        target_resource=target_resource,
        severity=severity,
        detail=detail,
        metadata_json=metadata or {},
    )
    db.add(entry)
    return entry
