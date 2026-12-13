"""API key generation, Argon2 hashing, and FastAPI authentication dependencies."""

import hmac
import secrets
from typing import Annotated

from fastapi import Depends, Header, HTTPException, status
from pwdlib import PasswordHash
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.config.settings import Settings, get_settings
from backend.app.db.session import get_db_session
from backend.app.models.entities import Agent, AgentAPIKey, utcnow

_password_hasher = PasswordHash.recommended()


def generate_api_key() -> tuple[str, str, str]:
    """Generate a high-entropy agent API key and return (raw_key, prefix, argon2_hash)."""
    prefix = f"asama_{secrets.token_hex(4)}"
    secret_part = secrets.token_urlsafe(32)
    raw_key = f"{prefix}_{secret_part}"
    key_hash = _password_hasher.hash(raw_key)
    return raw_key, prefix, key_hash


def verify_api_key_hash(raw_key: str, key_hash: str) -> bool:
    """Verify a raw API key against its stored Argon2 hash."""
    try:
        return _password_hasher.verify(raw_key, key_hash)
    except (ValueError, TypeError):
        return False


def extract_key_prefix(raw_key: str) -> str | None:
    """Extract the lookup prefix (asama_<8hex>) from a raw API key."""
    parts = raw_key.strip().split("_", 2)
    if len(parts) != 3 or parts[0] != "asama":
        return None
    return f"{parts[0]}_{parts[1]}"


def _resolve_bearer_or_header(
    x_api_key: str | None,
    authorization: str | None,
) -> str | None:
    if x_api_key and x_api_key.strip():
        return x_api_key.strip()
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
        if token:
            return token
    return None


async def get_authenticated_agent(
    db: Annotated[AsyncSession, Depends(get_db_session)],
    x_api_key: Annotated[str | None, Header(alias="X-API-Key")] = None,
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
) -> Agent:
    """Authenticate an agent strictly by API key (never trusting request-body agent IDs)."""
    raw_key = _resolve_bearer_or_header(x_api_key, authorization)
    if not raw_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing agent API key. Provide X-API-Key or Authorization: Bearer <key>.",
        )

    prefix = extract_key_prefix(raw_key)
    if not prefix:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid API key format.",
        )

    result = await db.execute(
        select(AgentAPIKey)
        .where(AgentAPIKey.key_prefix == prefix, AgentAPIKey.is_revoked.is_(False))
        .limit(5)
    )
    key_records = result.scalars().all()
    matched_record: AgentAPIKey | None = None
    for record in key_records:
        if verify_api_key_hash(raw_key, record.key_hash):
            matched_record = record
            break

    if matched_record is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or revoked API key.",
        )

    agent = await db.get(Agent, matched_record.agent_id)
    if agent is None or not agent.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Agent account is inactive or missing.",
        )

    matched_record.last_used_at = utcnow()
    await db.commit()
    return agent


async def require_admin_key(
    settings: Annotated[Settings, Depends(get_settings)],
    x_admin_key: Annotated[str | None, Header(alias="X-Admin-Key")] = None,
) -> str:
    """Validate administrative API key for privileged moderation/verification actions."""
    if not settings.admin_key_configured or not settings.admin_api_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="ADMIN_API_KEY is not configured on the server.",
        )
    if not x_admin_key or not hmac.compare_digest(x_admin_key.strip(), settings.admin_api_key):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid or missing X-Admin-Key header.",
        )
    return "admin"
