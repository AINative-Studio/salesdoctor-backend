"""SD-50: As a founder, I want to lock three agreed changes with my coach,
so that advice sticks between calls.

Acceptance criteria:
- Three changes can be saved with a name and date.
- They show on the dashboard and feed Today's Moves.

Endpoints:
- PUT /companies/{id}/agreed-changes
- GET /companies/{id}/agreed-changes
"""
from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.main import app
from app.stores.agreed_changes import agreed_changes_store
from app.stores.companies import companies_store
from app.stores.moves import moves_store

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


def _override_verified_user():
    return OWNER


def setup_function():
    companies_store.clear()
    agreed_changes_store.clear()
    moves_store.clear()
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    agreed_changes_store.clear()
    moves_store.clear()


def _create_company(name="Acme Inc"):
    resp = client.post("/companies", json={"name": name})
    assert resp.status_code == 201
    return resp.json()


def _three_changes():
    return {
        "changes": [
            {"name": "Call every lead within 1 hour", "agreed_date": "2026-12-01"},
            {"name": "Weekly pipeline review on Mondays", "agreed_date": "2026-12-02"},
            {"name": "Stop discounting without approval", "agreed_date": "2026-12-03"},
        ]
    }


def test_three_changes_can_be_saved_with_a_name_and_date():
    """AC: 'Three changes can be saved with a name and date.'"""
    company = _create_company()

    resp = client.put(
        f"/companies/{company['id']}/agreed-changes", json=_three_changes()
    )

    assert resp.status_code == 200
    body = resp.json()
    assert len(body["changes"]) == 3
    names = [c["name"] for c in body["changes"]]
    dates = [c["agreed_date"] for c in body["changes"]]
    assert names == [
        "Call every lead within 1 hour",
        "Weekly pipeline review on Mondays",
        "Stop discounting without approval",
    ]
    assert dates == ["2026-12-01", "2026-12-02", "2026-12-03"]


def test_locked_changes_can_be_read_back_on_the_dashboard():
    """AC: 'They show on the dashboard.'"""
    company = _create_company()
    client.put(f"/companies/{company['id']}/agreed-changes", json=_three_changes())

    resp = client.get(f"/companies/{company['id']}/agreed-changes")

    assert resp.status_code == 200
    assert len(resp.json()["changes"]) == 3


def test_a_company_with_no_locked_changes_gets_an_empty_list_not_an_error():
    company = _create_company()

    resp = client.get(f"/companies/{company['id']}/agreed-changes")

    assert resp.status_code == 200
    assert resp.json()["changes"] == []


def test_locking_a_new_set_replaces_the_previous_one():
    company = _create_company()
    client.put(f"/companies/{company['id']}/agreed-changes", json=_three_changes())

    second_lock = {
        "changes": [
            {"name": "Only outbound via LinkedIn", "agreed_date": "2026-12-10"},
        ]
    }
    resp = client.put(f"/companies/{company['id']}/agreed-changes", json=second_lock)

    assert resp.status_code == 200
    assert len(resp.json()["changes"]) == 1
    assert resp.json()["changes"][0]["name"] == "Only outbound via LinkedIn"

    read_back = client.get(f"/companies/{company['id']}/agreed-changes")
    assert len(read_back.json()["changes"]) == 1


def test_locking_more_than_three_changes_is_rejected():
    company = _create_company()
    too_many = {
        "changes": [
            {"name": f"Change {i}", "agreed_date": "2026-12-01"} for i in range(4)
        ]
    }

    resp = client.put(f"/companies/{company['id']}/agreed-changes", json=too_many)

    assert resp.status_code == 422


def test_locking_zero_changes_is_rejected():
    company = _create_company()

    resp = client.put(f"/companies/{company['id']}/agreed-changes", json={"changes": []})

    assert resp.status_code == 422


def test_locking_changes_feeds_todays_moves():
    """AC: 'They ... feed Today's Moves.' Each locked change appears as a
    move for the Executive role, linking back to the agreed_change KPI
    slot (SD-33's `kpi` field on Move)."""
    company = _create_company()

    client.put(f"/companies/{company['id']}/agreed-changes", json=_three_changes())

    moves_resp = client.get(
        f"/companies/{company['id']}/moves", params={"role": "Executive"}
    )
    assert moves_resp.status_code == 200
    moves = moves_resp.json()["moves"]
    assert len(moves) == 3
    assert all(m["kpi"] == "agreed_change" for m in moves)
    titles = [m["title"] for m in moves]
    assert "Agreed change: Call every lead within 1 hour" in titles
    assert "Agreed change: Weekly pipeline review on Mondays" in titles
    assert "Agreed change: Stop discounting without approval" in titles


def test_locking_a_new_set_appends_new_moves_without_deleting_old_ones():
    """Moves are append-only (SD-33's own contract) even though agreed
    changes themselves are a full replace — relocking a new set of changes
    must not silently delete history out of the moves feed."""
    company = _create_company()
    client.put(f"/companies/{company['id']}/agreed-changes", json=_three_changes())

    second_lock = {
        "changes": [{"name": "New priority", "agreed_date": "2026-12-15"}]
    }
    client.put(f"/companies/{company['id']}/agreed-changes", json=second_lock)

    moves_resp = client.get(
        f"/companies/{company['id']}/moves", params={"role": "Executive"}
    )
    titles = [m["title"] for m in moves_resp.json()["moves"]]
    assert "Agreed change: New priority" in titles
    # The earlier changes' moves still exist in history, even though they
    # are no longer the "currently locked" set under GET /agreed-changes.
    assert "Agreed change: Call every lead within 1 hour" in titles


def test_locking_changes_requires_authentication():
    company = _create_company()
    app.dependency_overrides.pop(require_ainative_user, None)

    resp = client.put(
        f"/companies/{company['id']}/agreed-changes", json=_three_changes()
    )

    assert resp.status_code == 401


def test_reading_changes_requires_authentication():
    company = _create_company()
    app.dependency_overrides.pop(require_ainative_user, None)

    resp = client.get(f"/companies/{company['id']}/agreed-changes")

    assert resp.status_code == 401


def test_locking_changes_404s_for_unknown_company():
    resp = client.put(
        "/companies/does-not-exist/agreed-changes", json=_three_changes()
    )

    assert resp.status_code == 404


def test_reading_changes_404s_for_unknown_company():
    resp = client.get("/companies/does-not-exist/agreed-changes")

    assert resp.status_code == 404


def test_agreed_changes_are_scoped_to_their_own_company_row_level_security():
    """Row-level security: company A's agreed changes must never be
    readable or overwritable through company B's id, even though both
    share the same process-wide store."""
    company_a = _create_company("Acme Inc")
    company_b = _create_company("Beta Co")
    client.put(f"/companies/{company_a['id']}/agreed-changes", json=_three_changes())

    read_resp = client.get(f"/companies/{company_b['id']}/agreed-changes")
    assert read_resp.status_code == 200
    assert read_resp.json()["changes"] == []

    # Locking changes under company B must not touch company A's set.
    client.put(
        f"/companies/{company_b['id']}/agreed-changes",
        json={"changes": [{"name": "Beta's own change", "agreed_date": "2026-12-05"}]},
    )
    a_after = client.get(f"/companies/{company_a['id']}/agreed-changes")
    assert len(a_after.json()["changes"]) == 3
    a_names = [c["name"] for c in a_after.json()["changes"]]
    assert "Beta's own change" not in a_names
