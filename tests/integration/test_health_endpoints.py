"""Integration tests for FastAPI liveness, readiness, CORS, and system diagnostics."""

import pytest
from fastapi.testclient import TestClient

from backend.app.core.config.settings import Settings
from backend.app.main import create_app
from backend.app.schemas.health import DependencyCheck, DependencyStatus


def test_liveness_and_unconfigured_readiness_endpoints() -> None:
    settings = Settings(_env_file=None)
    app = create_app(settings=settings)
    client = TestClient(app)

    live_res = client.get("/health/live")
    assert live_res.status_code == 200
    assert live_res.json()["status"] == "alive"

    ready_res = client.get("/health/ready")
    assert ready_res.status_code == 503
    ready_data = ready_res.json()
    assert ready_data["ready"] is False
    assert ready_data["status"] == "setup_required"
    assert ready_data["mode"] == "setup"

    status_res = client.get("/api/v1/system/status")
    assert status_res.status_code == 200
    status_data = status_res.json()
    assert status_data["mode"] == "setup"
    assert status_data["database"]["status"] == "unconfigured"
    assert status_data["redis"]["status"] == "unconfigured"
    assert status_data["architecture"]["relevance_threshold"] == 0.75
    assert status_data["architecture"]["candidate_top_k"] == 50
    assert status_data["architecture"]["max_notification_recipients"] == 5


def test_readiness_reports_degraded_when_services_unreachable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_pg_down(_settings: Settings) -> DependencyCheck:
        return DependencyCheck(
            name="postgresql",
            status=DependencyStatus.UNAVAILABLE,
            configured=True,
            detail="Connection refused",
        )

    async def fake_redis_down(_settings: Settings) -> DependencyCheck:
        return DependencyCheck(
            name="redis",
            status=DependencyStatus.UNAVAILABLE,
            configured=True,
            detail="Connection refused",
        )

    monkeypatch.setattr("backend.app.services.health_service.check_postgres_health", fake_pg_down)
    monkeypatch.setattr("backend.app.services.health_service.check_redis_health", fake_redis_down)

    settings = Settings(
        _env_file=None,
        database_url="postgresql+psycopg://user:pass@127.0.0.1:5999/asama",
        redis_url="redis://127.0.0.1:6999/0",
    )
    app = create_app(settings=settings)
    client = TestClient(app)

    ready_res = client.get("/health/ready")
    assert ready_res.status_code == 503
    assert ready_res.json()["status"] == "degraded"
    assert ready_res.json()["ready"] is False


def test_cors_allows_configured_frontend_origin() -> None:
    settings = Settings(_env_file=None)
    app = create_app(settings=settings)
    client = TestClient(app)

    res = client.options(
        "/api/v1/system/status",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert res.status_code == 200
    assert res.headers.get("access-control-allow-origin") == "http://localhost:5173"
