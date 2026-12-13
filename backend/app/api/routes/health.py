"""Health, readiness, and system status API routes."""

from typing import Annotated

from fastapi import APIRouter, Depends, Response, status

from backend.app.core.config.settings import Settings, get_settings
from backend.app.schemas.health import (
    LivenessResponse,
    ReadinessResponse,
    SystemStatusResponse,
)
from backend.app.services.health_service import (
    build_liveness,
    build_readiness,
    build_system_status,
)

health_router = APIRouter(tags=["Health & Readiness"])
system_router = APIRouter(tags=["System Diagnostics"])
SettingsDep = Annotated[Settings, Depends(get_settings)]


@health_router.get("/health/live", response_model=LivenessResponse)
async def get_liveness(settings: SettingsDep) -> LivenessResponse:
    """Application liveness probe (reports FastAPI process health only)."""
    return build_liveness(settings)


@health_router.get(
    "/health/ready",
    response_model=ReadinessResponse,
    responses={status.HTTP_503_SERVICE_UNAVAILABLE: {"model": ReadinessResponse}},
)
async def get_readiness(
    response: Response,
    settings: SettingsDep,
) -> ReadinessResponse:
    """Dependency readiness probe (503 when PostgreSQL/pgvector or Redis is unavailable)."""
    readiness = await build_readiness(settings)
    if not readiness.ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return readiness


@system_router.get("/system/status", response_model=SystemStatusResponse)
async def get_system_status(
    settings: SettingsDep,
) -> SystemStatusResponse:
    """Return full diagnostic status for the frontend dashboard without masking errors."""
    return await build_system_status(settings)
