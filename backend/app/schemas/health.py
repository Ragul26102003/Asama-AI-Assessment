"""Health, readiness, and system status response schemas."""

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class DependencyStatus(str, Enum):
    """Health state of an external service or subsystem."""

    HEALTHY = "healthy"
    DEGRADED = "degraded"
    UNAVAILABLE = "unavailable"
    UNCONFIGURED = "unconfigured"


class DependencyCheck(BaseModel):
    """Detailed health check result for a required external dependency."""

    name: str
    status: DependencyStatus
    configured: bool
    required: bool = True
    detail: str
    latency_ms: float | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class AIProviderStatus(BaseModel):
    """Configuration status for an AI model provider (never exposes secrets)."""

    provider: str
    configured: bool
    role: str
    model: str
    detail: str


class LivenessResponse(BaseModel):
    """FastAPI process liveness response."""

    status: str
    service: str
    version: str
    timestamp: datetime


class ReadinessResponse(BaseModel):
    """Dependency readiness response."""

    status: str
    ready: bool
    mode: str
    timestamp: datetime
    dependencies: list[DependencyCheck]
    unavailable_capabilities: list[str]
    setup_instructions: list[str]


class ArchitectureParameters(BaseModel):
    """Reference architecture parameters active in configuration."""

    database_engine: str = "PostgreSQL + pgvector"
    vector_index: str = "HNSW"
    event_bus: str = "Redis Streams"
    candidate_top_k: int
    relevance_threshold: float
    max_notification_recipients: int
    hnsw_m: int
    hnsw_ef_construction: int
    webhook_signing_algorithm: str = "HMAC-SHA256"
    webhook_signing_configured: bool


class SystemStatusResponse(BaseModel):
    """Comprehensive system diagnostics for the frontend dashboard."""

    service: str
    version: str
    environment: str
    mode: str
    ready: bool
    timestamp: datetime
    backend: DependencyCheck
    database: DependencyCheck
    redis: DependencyCheck
    ai_providers: list[AIProviderStatus]
    architecture: ArchitectureParameters
    unavailable_capabilities: list[str]
    setup_instructions: list[str]
