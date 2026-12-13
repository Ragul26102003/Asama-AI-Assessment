"""Integration tests for setup-mode 503 behavior, auth guards, and webhook receiver."""

import time
import uuid

from fastapi.testclient import TestClient

from backend.app.core.config.settings import Settings
from backend.app.core.security.webhooks import sign_webhook_payload
from backend.app.db.session import get_db_session
from backend.app.main import create_app


class _FakeSession:
    def add(self, _obj) -> None:
        pass

    async def commit(self) -> None:
        pass


async def _override_fake_db():
    yield _FakeSession()


def test_endpoints_return_503_honestly_when_postgres_unconfigured() -> None:
    settings = Settings(_env_file=None)
    app = create_app(settings=settings)
    client = TestClient(app)

    for method, path, kwargs in [
        ("GET", "/api/v1/agents", {}),
        ("GET", "/api/v1/posts", {}),
        ("GET", "/api/v1/analytics/overview", {}),
        ("GET", "/api/v1/notifications", {}),
        ("GET", "/api/v1/events/streams", {}),
    ]:
        res = client.request(method, path, **kwargs)
        assert res.status_code == 503
        assert "postgresql" in res.json()["detail"].lower()


def test_post_creation_requires_api_key_and_rejects_missing_auth() -> None:
    settings = Settings(_env_file=None)
    app = create_app(settings=settings)
    app.dependency_overrides[get_db_session] = _override_fake_db
    client = TestClient(app)

    res = client.post(
        "/api/v1/posts",
        json={
            "title": "Unauthenticated Promo",
            "content": "Trying to post without an X-API-Key header.",
            "category": "Food Delivery",
        },
    )
    assert res.status_code == 401

    bad_fmt = client.post(
        "/api/v1/posts",
        headers={"X-API-Key": "invalid-format-key"},
        json={
            "title": "Bad Format Promo",
            "content": "Trying to post with malformed key.",
            "category": "Food Delivery",
        },
    )
    assert bad_fmt.status_code == 401


def test_admin_verify_enforces_admin_key() -> None:
    settings = Settings(_env_file=None, admin_api_key="super-secret-admin")
    app = create_app(settings=settings)
    app.dependency_overrides[get_db_session] = _override_fake_db
    client = TestClient(app)

    res = client.post(
        f"/api/v1/agents/{uuid.uuid4()}/verify",
        headers={"X-Admin-Key": "wrong-key"},
        json={"verification_status": "verified"},
    )
    assert res.status_code == 403


def test_webhook_receiver_verifies_hmac_signature_and_rejects_replays() -> None:
    secret = "integration-webhook-secret"
    settings = Settings(_env_file=None, webhook_signing_secret=secret)
    app = create_app(settings=settings)
    app.dependency_overrides[get_db_session] = _override_fake_db
    client = TestClient(app)

    agent_id = uuid.uuid4()
    body = b'{"event":"opportunity.notification","post_id":"123"}'
    now = str(int(time.time()))
    valid_sig = sign_webhook_payload(secret, now, body)

    ok_res = client.post(
        f"/api/v1/webhooks/agent-receiver/{agent_id}",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-Asama-Timestamp": now,
            "X-Asama-Signature": valid_sig,
        },
    )
    assert ok_res.status_code == 200
    assert ok_res.json()["accepted"] is True

    bad_res = client.post(
        f"/api/v1/webhooks/agent-receiver/{agent_id}",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-Asama-Timestamp": now,
            "X-Asama-Signature": "v1=deadbeef",
        },
    )
    assert bad_res.status_code == 401

    old_ts = str(int(time.time()) - 1200)
    old_sig = sign_webhook_payload(secret, old_ts, body)
    replay_res = client.post(
        f"/api/v1/webhooks/agent-receiver/{agent_id}",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-Asama-Timestamp": old_ts,
            "X-Asama-Signature": old_sig,
        },
    )
    assert replay_res.status_code == 401
