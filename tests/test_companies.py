from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.main import app
from app.stores.companies import companies_store

client = TestClient(app)

VERIFIED_USER = {
    "status": "READY",
    "email": "owner@example.com",
    "user_id": "11111111-1111-1111-1111-111111111111",
    "project_id": "proj-1",
    "organization_id": "org-1",
    "auth_method": "api_key",
    "tier": "pro",
    "role": "user",
}


def _override_verified_user():
    return VERIFIED_USER


def setup_function():
    companies_store.clear()
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()


def test_create_company_returns_201():
    resp = client.post("/companies", json={"name": "Acme Inc"})
    assert resp.status_code == 201


def test_create_company_gets_its_own_id():
    resp_a = client.post("/companies", json={"name": "Acme Inc"})
    resp_b = client.post("/companies", json={"name": "Beta Co"})

    id_a = resp_a.json()["id"]
    id_b = resp_b.json()["id"]

    assert id_a
    assert id_b
    assert id_a != id_b


def test_create_company_saves_its_name():
    resp = client.post("/companies", json={"name": "Acme Inc"})
    body = resp.json()
    assert body["name"] == "Acme Inc"


def test_create_company_creator_becomes_owner():
    resp = client.post("/companies", json={"name": "Acme Inc"})
    body = resp.json()
    assert body["owner_user_id"] == VERIFIED_USER["user_id"]
    assert body["owner_email"] == VERIFIED_USER["email"]


def test_create_company_requires_authentication():
    app.dependency_overrides.pop(require_ainative_user, None)
    resp = client.post("/companies", json={"name": "Acme Inc"})
    assert resp.status_code == 401


def test_create_company_requires_a_name():
    resp = client.post("/companies", json={"name": ""})
    assert resp.status_code == 422


def test_create_company_persists_for_later_retrieval():
    create_resp = client.post("/companies", json={"name": "Acme Inc"})
    company_id = create_resp.json()["id"]

    assert company_id in companies_store
    assert companies_store[company_id]["name"] == "Acme Inc"
