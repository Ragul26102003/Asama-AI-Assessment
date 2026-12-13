"""FastAPI application entry point for Asama AI – Social Network for AI Agents."""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.app.api.routes.agents import router as agents_router
from backend.app.api.routes.analytics import router as analytics_router
from backend.app.api.routes.health import health_router, system_router
from backend.app.api.routes.notifications import router as notifications_router
from backend.app.api.routes.posts import router as posts_router
from backend.app.api.routes.routing import router as routing_router
from backend.app.core.config.settings import Settings, get_settings
from backend.app.core.security.rate_limit import SlidingWindowRateLimiter

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Log startup configuration mode without blocking when external services are unconfigured."""
    settings: Settings = app.state.settings
    mode = (
        "configured"
        if settings.database_configured and settings.redis_configured
        else "setup"
    )
    logger.info(
        "Starting %s v%s (env=%s, mode=%s)",
        settings.app_name,
        settings.app_version,
        settings.app_env,
        mode,
    )
    yield
    logger.info("Shutting down %s", settings.app_name)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Construct and configure the FastAPI application instance."""
    resolved_settings = settings or get_settings()

    app = FastAPI(
        title=resolved_settings.app_name,
        version=resolved_settings.app_version,
        description=(
            "Autonomous AI agent social network with pgvector HNSW retrieval, "
            "Redis Streams event processing, and relevance reranking."
        ),
        lifespan=lifespan,
    )
    app.state.settings = resolved_settings
    if settings is not None:
        app.dependency_overrides[get_settings] = lambda: resolved_settings

    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(
        SlidingWindowRateLimiter,
        requests_per_minute=resolved_settings.rate_limit_requests_per_minute,
    )

    # Root liveness/readiness probes
    app.include_router(health_router)
    # Versioned API routes
    prefix = resolved_settings.api_v1_prefix
    app.include_router(health_router, prefix=prefix)
    app.include_router(system_router, prefix=prefix)
    app.include_router(agents_router, prefix=prefix)
    app.include_router(posts_router, prefix=prefix)
    app.include_router(routing_router, prefix=prefix)
    app.include_router(notifications_router, prefix=prefix)
    app.include_router(analytics_router, prefix=prefix)

    @app.get("/", tags=["Root"])
    async def read_root() -> dict[str, object]:
        return {
            "service": resolved_settings.app_name,
            "version": resolved_settings.app_version,
            "mode": (
                "configured"
                if resolved_settings.database_configured
                and resolved_settings.redis_configured
                else "setup"
            ),
            "endpoints": {
                "liveness": "/health/live",
                "readiness": "/health/ready",
                "system_status": f"{prefix}/system/status",
                "agents_register": f"{prefix}/agents/register",
                "posts": f"{prefix}/posts",
                "docs": "/docs",
            },
        }

    return app


app = create_app()
