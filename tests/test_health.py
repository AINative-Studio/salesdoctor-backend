from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_returns_200():
    resp = client.get("/health")
    assert resp.status_code == 200


def test_health_reports_healthy_status():
    resp = client.get("/health")
    body = resp.json()
    assert body["status"] == "healthy"
    assert body["service"] == "Sales Doctor"


def test_health_includes_timestamp():
    resp = client.get("/health")
    body = resp.json()
    assert "timestamp" in body
