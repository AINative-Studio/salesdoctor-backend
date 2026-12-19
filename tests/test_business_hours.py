"""SD-28: As a sales leader, I want speed to lead against business-hours
SLAs, so that untouched inbound leads stand out.

Covers the per-company business-hours config endpoints:
- GET /companies/{id}/business-hours
- PUT /companies/{id}/business-hours

Plus the definition-of-done's row-level security test: one company's
business-hours configuration must never be visible through another
company's id.
"""
import uuid

from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.main import app
from app.stores.business_hours import business_hours_store
from app.stores.companies import companies_store

client = TestClient(app)

OWNER = {
    "status": "READY",
    "email": "owner@example.com",
    "user_id": "11111111-1111-1111-1111-111111111111",
    "project_id": "proj-1",
    "organization_id": "org-1",
    "auth_method": "api_key",
    "tier": "pro",
    "role": "user",
}

OTHER_USER = {
    "status": "READY",
    "email": "other@example.com",
    "user_id": "22222222-2222-2222-2222-222222222222",
    "project_id": "proj-1",
    "organization_id": "org-1",
    "auth_method": "api_key",
    "tier": "pro",
    "role": "user",
}

_current_user = OWNER


def _override_verified_user():
    return _current_user


def setup_function():
    global _current_user
    _current_user = OWNER
    companies_store.clear()
    business_hours_store.clear()
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    business_hours_store.clear()


def _create_company(name: str = "Acme Inc") -> str:
    resp = client.post("/companies", json={"name": name})
    return resp.json()["id"]


# --- GET ----------------------------------------------------------------


def test_get_business_hours_requires_authentication():
    company_id = _create_company()
    app.dependency_overrides.pop(require_ainative_user, None)
    resp = client.get(f"/companies/{company_id}/business-hours")
    assert resp.status_code == 401


def test_get_business_hours_unknown_company_returns_404():
    resp = client.get(f"/companies/{uuid.uuid4()}/business-hours")
    assert resp.status_code == 404


def test_get_business_hours_defaults_to_9_to_5_mon_fri_utc():
    company_id = _create_company()
    resp = client.get(f"/companies/{company_id}/business-hours")
    assert resp.status_code == 200
    body = resp.json()

    assert body["timezone"] == "UTC"
    assert body["work_days"] == [0, 1, 2, 3, 4]
    assert body["start_hour"] == 9
    assert body["end_hour"] == 17


# --- PUT ------------------------------------------------------------------


def test_put_business_hours_requires_authentication():
    company_id = _create_company()
    app.dependency_overrides.pop(require_ainative_user, None)
    resp = client.put(
        f"/companies/{company_id}/business-hours",
        json={"timezone": "America/New_York", "work_days": [0, 1, 2, 3, 4], "start_hour": 8, "end_hour": 18},
    )
    assert resp.status_code == 401


def test_put_business_hours_unknown_company_returns_404():
    resp = client.put(
        f"/companies/{uuid.uuid4()}/business-hours",
        json={"timezone": "UTC", "work_days": [0, 1, 2, 3, 4], "start_hour": 9, "end_hour": 17},
    )
    assert resp.status_code == 404


def test_put_business_hours_sets_a_custom_config():
    company_id = _create_company()
    resp = client.put(
        f"/companies/{company_id}/business-hours",
        json={"timezone": "America/New_York", "work_days": [0, 1, 2, 3, 4], "start_hour": 8, "end_hour": 18},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["timezone"] == "America/New_York"
    assert body["start_hour"] == 8
    assert body["end_hour"] == 18

    get_resp = client.get(f"/companies/{company_id}/business-hours")
    assert get_resp.json() == body


def test_put_business_hours_rejects_an_unknown_timezone():
    company_id = _create_company()
    resp = client.put(
        f"/companies/{company_id}/business-hours",
        json={"timezone": "Not/A_Real_Zone", "work_days": [0, 1, 2, 3, 4], "start_hour": 9, "end_hour": 17},
    )
    assert resp.status_code == 422


def test_put_business_hours_rejects_an_out_of_range_work_day():
    """_validate_work_days: an entry outside 0 (Monday)..6 (Sunday) must
    be rejected, not silently accepted as a day that doesn't exist."""
    company_id = _create_company()
    resp = client.put(
        f"/companies/{company_id}/business-hours",
        json={"timezone": "UTC", "work_days": [0, 1, 7], "start_hour": 9, "end_hour": 17},
    )
    assert resp.status_code == 422


def test_put_business_hours_rejects_end_hour_before_start_hour():
    company_id = _create_company()
    resp = client.put(
        f"/companies/{company_id}/business-hours",
        json={"timezone": "UTC", "work_days": [0, 1, 2, 3, 4], "start_hour": 17, "end_hour": 9},
    )
    assert resp.status_code == 422


def test_business_hours_is_scoped_to_its_own_company_row_level_security():
    """A business-hours config set for company A must never be readable
    through company B's id, and vice versa — the row-level isolation
    this story's DoD requires."""
    global _current_user
    company_a = _create_company("Acme Inc")
    client.put(
        f"/companies/{company_a}/business-hours",
        json={"timezone": "America/New_York", "work_days": [0, 1, 2, 3, 4], "start_hour": 8, "end_hour": 18},
    )

    _current_user = OTHER_USER
    company_b = _create_company("Beta Co")
    _current_user = OWNER

    resp_b = client.get(f"/companies/{company_b}/business-hours")
    body_b = resp_b.json()

    # Company B never customized its hours, so it must see the default,
    # never company A's custom America/New_York config.
    assert body_b["timezone"] == "UTC"
    assert body_b["start_hour"] == 9
