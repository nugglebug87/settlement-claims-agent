import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy import create_engine

from app.main import app
from app.db import get_db
from app.models import Base
from app.config import settings


@pytest.fixture
def client(monkeypatch):
    from app import auth

    monkeypatch.setattr(auth, "_attempts", auth.defaultdict(auth.deque))
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    sessions = sessionmaker(engine, expire_on_commit=False)

    def override_db():
        with sessions() as db:
            yield db

    app.dependency_overrides[get_db] = override_db
    monkeypatch.setattr(settings, "app_password", "test-password-123456")
    monkeypatch.setattr(settings, "session_secret", "test-secret-" * 5)
    monkeypatch.setattr(settings, "worker_enabled", False)
    monkeypatch.setattr(settings, "redis_url", "")
    with TestClient(app, raise_server_exceptions=True) as client:
        yield client
    app.dependency_overrides.clear()
    engine.dispose()


def login(client):
    result = client.post(
        "/api/login", json={"password": "test-password-123456"}, headers={"Origin": settings.app_url}
    )
    assert result.status_code == 200
    return {"X-CSRF-Token": result.json()["csrf_token"], "Origin": settings.app_url}


def test_api_requires_login(client):
    assert client.get("/api/dashboard").status_code == 401


def test_installable_app_assets_preserve_private_api_auth(client):
    import io
    import struct

    page = client.get("/")
    assert 'rel="manifest"' in page.text
    manifest_response = client.get("/static/manifest.webmanifest")
    assert manifest_response.status_code == 200
    manifest = manifest_response.json()
    assert manifest["start_url"] == manifest["scope"] == "/"
    assert manifest["display"] == "standalone"
    for icon in manifest["icons"]:
        response = client.get(icon["src"])
        assert response.status_code == 200
        assert response.headers["content-type"] == "image/png"
        dimensions = struct.unpack(">II", io.BytesIO(response.content).getvalue()[16:24])
        assert icon["sizes"] == f"{dimensions[0]}x{dimensions[1]}"
    assert {icon["sizes"] for icon in manifest["icons"]} == {"192x192", "512x512"}
    worker = client.get("/sw.js")
    assert worker.status_code == 200
    assert "application/javascript" in worker.headers["content-type"]
    assert worker.headers["cache-control"] == "no-cache"
    assert "frame-ancestors 'none'" in worker.headers["content-security-policy"]
    assert client.get("/api/dashboard").status_code == 401


def test_profile_write_requires_csrf(client):
    login(client)
    assert client.put("/api/profile", json={"name": "Test", "facts": {}}).status_code == 403


def test_profile_roundtrip_and_empty_dashboard(client):
    headers = login(client)
    response = client.put(
        "/api/profile", headers=headers, json={"name": "Test", "facts": {"state": "CA", "purchased": False}}
    )
    assert response.status_code == 200
    assert client.get("/api/profile").json()["facts"]["purchased"] is False
    response = client.get("/api/dashboard")
    assert response.status_code == 200
    assert response.json()["opportunities"] == []


def test_invalid_deadline_and_money_are_rejected(client):
    headers = login(client)
    response = client.post(
        "/api/opportunities",
        headers=headers,
        json={
            "title": "Test fixture",
            "official_url": "https://example.com",
            "deadline": "2030-01-01T12:00:00",
            "expected_payout": -1,
        },
    )
    assert response.status_code == 422


def test_profile_rejects_invalid_fact_names_and_nonfinite_values(client):
    headers = login(client)
    for facts in (
        {"bad-key": "value"},
        {"a" * 101: "value"},
        {"nested": {"unexpected": True}},
    ):
        response = client.put(
            "/api/profile",
            headers=headers,
            json={"name": "Synthetic test person", "facts": facts},
        )
        assert response.status_code == 422
    response = client.put(
        "/api/profile",
        headers={**headers, "Content-Type": "application/json"},
        content='{"name":"Synthetic test person","facts":{"value":1e309}}',
    )
    assert response.status_code == 422
    assert (
        client.put(
            "/api/profile",
            headers=headers,
            json={"name": "Synthetic test person", "facts": {"state": "MN", "purchased": False}},
        ).status_code
        == 200
    )
