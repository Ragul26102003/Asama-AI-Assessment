"""Unit tests for configuration parsing, secret sanitization, and health service logic."""

import pytest

from backend.app.core.config.settings import (
    Settings,
    is_configured_value,
    sanitize_connection_error,
)
from backend.app.schemas.health import DependencyCheck, DependencyStatus
from backend.app.services.health_service import build_readiness, build_system_status


def test_is_configured_value_rejects_empty_and_placeholders() -> None:
    assert is_configured_value(None) is False
    assert is_configured_value("") is False
    assert is_configured_value("   ") is False
    assert is_configured_value("change-me-secret") is False
    assert is_configured_value("your-openrouter-api-key-here") is False
    assert is_configured_value("sk-your-key") is False
    assert is_configured_value("sk-or-v1-valid-looking-key") is True


def test_sanitize_connection_error_strips_credentials() -> None:
    exc = RuntimeError("could not connect to postgresql://admin:supersecret@db.example.com:5432/app")
    sanitized = sanitize_connection_error(exc)
    assert "supersecret" not in sanitized
    assert "db.example.com:5432/app" in sanitized


def test_settings_reference_architecture_defaults() -> None:
    settings = Settings(_env_file=None)
    assert settings.candidate_top_k == 50
    assert settings.relevance_threshold == 0.75
    assert settings.max_notification_recipients == 5
    assert settings.hnsw_m == 16
    assert settings.hnsw_ef_construction == 64
    assert settings.database_configured is False
    assert settings.redis_configured is False


@pytest.mark.asyncio
async def test_system_status_enters_setup_mode_when_unconfigured() -> None:
    settings = Settings(_env_file=None)
    status_report = await build_system_status(settings)

    assert status_report.mode == "setup"
    assert status_report.ready is False
    assert status_report.database.status == DependencyStatus.UNCONFIGURED
    assert status_report.redis.status == DependencyStatus.UNCONFIGURED
    assert len(status_report.unavailable_capabilities) >= 3
    assert len(status_report.setup_instructions) >= 3


@pytest.mark.asyncio
async def test_readiness_returns_ready_only_when_dependencies_healthy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_pg_ok(_settings: Settings) -> DependencyCheck:
        return DependencyCheck(
            name="postgresql",
            status=DependencyStatus.HEALTHY,
            configured=True,
            detail="ok",
        )

    async def fake_redis_ok(_settings: Settings) -> DependencyCheck:
        return DependencyCheck(
            name="redis",
            status=DependencyStatus.HEALTHY,
            configured=True,
            detail="ok",
        )

    monkeypatch.setattr("backend.app.services.health_service.check_postgres_health", fake_pg_ok)
    monkeypatch.setattr("backend.app.services.health_service.check_redis_health", fake_redis_ok)

    settings = Settings(
        _env_file=None,
        database_url="postgresql+psycopg://user:pass@localhost:5432/asama",
        redis_url="redis://localhost:6379/0",
    )
    readiness = await build_readiness(settings)
    assert readiness.ready is True
    assert readiness.status == "ready"
    assert readiness.mode == "operational"
