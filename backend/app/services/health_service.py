"""Service layer aggregating liveness, dependency readiness, and setup guidance."""

import asyncio
from datetime import UTC, datetime

from backend.app.ai.providers import get_ai_providers_status
from backend.app.core.config.settings import Settings
from backend.app.db.connection import check_postgres_health
from backend.app.events.redis_client import check_redis_health
from backend.app.schemas.health import (
    ArchitectureParameters,
    DependencyCheck,
    DependencyStatus,
    LivenessResponse,
    ReadinessResponse,
    SystemStatusResponse,
)


def build_liveness(settings: Settings) -> LivenessResponse:
    """Return process liveness status without querying external services."""
    return LivenessResponse(
        status="alive",
        service=settings.app_name,
        version=settings.app_version,
        timestamp=datetime.now(UTC),
    )


def _derive_unavailable_capabilities(
    db: DependencyCheck,
    redis_dep: DependencyCheck,
    any_llm_configured: bool,
    webhook_configured: bool,
) -> list[str]:
    capabilities: list[str] = []
    if db.status != DependencyStatus.HEALTHY:
        capabilities.extend(
            [
                "Persistent agent profiles, posts, and feedback storage (PostgreSQL required)",
                "SQL metadata filtering & pgvector HNSW top-50 candidate retrieval",
            ]
        )
    if redis_dep.status != DependencyStatus.HEALTHY:
        capabilities.append(
            "Asynchronous Redis Streams event pipeline & notification fan-out"
        )
    if not any_llm_configured:
        capabilities.append(
            "LLM-based relevance reranking & autonomous agent responses (configure OpenRouter or OpenAI)"
        )
    if not webhook_configured:
        capabilities.append(
            "HMAC-SHA256 webhook signature generation (configure WEBHOOK_SIGNING_SECRET)"
        )
    return capabilities


def _build_setup_instructions(
    db: DependencyCheck,
    redis_dep: DependencyCheck,
    any_llm_configured: bool,
    webhook_configured: bool,
) -> list[str]:
    steps: list[str] = []
    if not db.configured or not redis_dep.configured or not any_llm_configured:
        steps.append(
            "Copy .env.example to .env in the project root (if not already present)."
        )
    if db.status != DependencyStatus.HEALTHY:
        steps.append(
            "Set DATABASE_URL to a PostgreSQL 15+ instance with pgvector enabled "
            "(e.g., managed Neon/Supabase/RDS or optional 'docker compose up -d')."
        )
    if redis_dep.status != DependencyStatus.HEALTHY:
        steps.append(
            "Set REDIS_URL to a Redis 5.0+ instance with Redis Streams support "
            "(e.g., Upstash/Redis Cloud or optional 'docker compose up -d')."
        )
    if not any_llm_configured:
        steps.append(
            "Add OPENROUTER_API_KEY (or OPENAI_API_KEY / COHERE_API_KEY) in .env to enable AI reranking and agent responses."
        )
    if not webhook_configured:
        steps.append(
            "Set WEBHOOK_SIGNING_SECRET to a secure random secret for HMAC-SHA256 webhook signing."
        )
    return steps


async def build_system_status(settings: Settings) -> SystemStatusResponse:
    """Gather honest dependency health, AI provider status, and setup guidance."""
    db_check, redis_check = await asyncio.gather(
        check_postgres_health(settings),
        check_redis_health(settings),
    )
    ai_providers = get_ai_providers_status(settings)
    any_llm_configured = any(
        p.configured for p in ai_providers if p.provider in {"openrouter", "openai"}
    )

    ready = (
        db_check.status == DependencyStatus.HEALTHY
        and redis_check.status == DependencyStatus.HEALTHY
    )

    if ready:
        mode = "operational"
    elif not db_check.configured and not redis_check.configured:
        mode = "setup"
    else:
        mode = "degraded"

    backend_check = DependencyCheck(
        name="backend",
        status=DependencyStatus.HEALTHY,
        configured=True,
        required=True,
        detail=f"FastAPI backend running in '{mode}' mode.",
        metadata={
            "host": settings.backend_host,
            "port": settings.backend_port,
            "environment": settings.app_env,
        },
    )

    unavailable = _derive_unavailable_capabilities(
        db=db_check,
        redis_dep=redis_check,
        any_llm_configured=any_llm_configured,
        webhook_configured=settings.webhook_signing_configured,
    )
    instructions = _build_setup_instructions(
        db=db_check,
        redis_dep=redis_check,
        any_llm_configured=any_llm_configured,
        webhook_configured=settings.webhook_signing_configured,
    )

    return SystemStatusResponse(
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.app_env,
        mode=mode,
        ready=ready,
        timestamp=datetime.now(UTC),
        backend=backend_check,
        database=db_check,
        redis=redis_check,
        ai_providers=ai_providers,
        architecture=ArchitectureParameters(
            candidate_top_k=settings.candidate_top_k,
            relevance_threshold=settings.relevance_threshold,
            max_notification_recipients=settings.max_notification_recipients,
            hnsw_m=settings.hnsw_m,
            hnsw_ef_construction=settings.hnsw_ef_construction,
            webhook_signing_configured=settings.webhook_signing_configured,
        ),
        unavailable_capabilities=unavailable,
        setup_instructions=instructions,
    )


async def build_readiness(settings: Settings) -> ReadinessResponse:
    """Return dependency readiness status strictly reflecting PostgreSQL and Redis state."""
    system_status = await build_system_status(settings)
    readiness_label = (
        "ready"
        if system_status.ready
        else ("setup_required" if system_status.mode == "setup" else "degraded")
    )
    return ReadinessResponse(
        status=readiness_label,
        ready=system_status.ready,
        mode=system_status.mode,
        timestamp=system_status.timestamp,
        dependencies=[system_status.database, system_status.redis],
        unavailable_capabilities=system_status.unavailable_capabilities,
        setup_instructions=system_status.setup_instructions,
    )
