"""SD-33: As a user, I want Today's Moves for my role, so that I know what
to do now.

Acceptance criteria:
- Each role sees at most five moves, most urgent first.
- Each move links to the KPI behind it.

Endpoint: GET /companies/{id}/moves

SD-34: As a user, I want to check off a move, so that the team knows it's
done.

Acceptance criteria:
- Checking a move updates it for the whole team.
- A person can add their own move.

Endpoint: PATCH /companies/{id}/moves/{move_id}
"""
from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.main import app
from app.stores.companies import companies_store
from app.stores.moves import moves_store, record_move, set_move_done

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
    moves_store.clear()
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    moves_store.clear()


def _create_company(name="Acme Inc"):
    resp = client.post("/companies", json={"name": name})
    assert resp.status_code == 201
    return resp.json()


def test_moves_are_returned_most_urgent_first():
    """AC: 'Each role sees ... moves, most urgent first.'"""
    company = _create_company()
    record_move(company["id"], "Sales", "pipeline_coverage", "Follow up on stalled deal", 2.0)
    record_move(company["id"], "Sales", "speed_to_lead", "Call new lead within SLA", 9.0)
    record_move(company["id"], "Sales", "dark_deals", "Re-engage dark deal", 5.0)

    resp = client.get(f"/companies/{company['id']}/moves", params={"role": "Sales"})

    assert resp.status_code == 200
    titles = [m["title"] for m in resp.json()["moves"]]
    assert titles == [
        "Call new lead within SLA",
        "Re-engage dark deal",
        "Follow up on stalled deal",
    ]


def test_each_move_links_to_the_kpi_behind_it():
    """AC: 'Each move links to the KPI behind it.'"""
    company = _create_company()
    record_move(company["id"], "Sales", "speed_to_lead", "Call new lead within SLA", 9.0)

    resp = client.get(f"/companies/{company['id']}/moves", params={"role": "Sales"})

    moves = resp.json()["moves"]
    assert moves[0]["kpi"] == "speed_to_lead"


def test_at_most_five_moves_are_returned_even_with_more_available():
    """AC: 'Each role sees at most five moves.'"""
    company = _create_company()
    for i in range(7):
        record_move(company["id"], "Sales", "kpi", f"Move {i}", urgency_score=float(i))

    resp = client.get(f"/companies/{company['id']}/moves", params={"role": "Sales"})

    assert len(resp.json()["moves"]) == 5


def test_only_the_requested_role_sees_its_own_moves():
    company = _create_company()
    record_move(company["id"], "Sales", "kpi", "Sales move", 5.0)
    record_move(company["id"], "Marketing", "kpi", "Marketing move", 5.0)

    resp = client.get(f"/companies/{company['id']}/moves", params={"role": "Sales"})

    titles = [m["title"] for m in resp.json()["moves"]]
    assert titles == ["Sales move"]


def test_a_role_with_no_moves_gets_an_empty_list_not_an_error():
    company = _create_company()

    resp = client.get(f"/companies/{company['id']}/moves", params={"role": "Sales"})

    assert resp.status_code == 200
    assert resp.json()["moves"] == []


def test_moves_requires_authentication():
    company = _create_company()
    app.dependency_overrides.pop(require_ainative_user, None)

    resp = client.get(f"/companies/{company['id']}/moves", params={"role": "Sales"})

    assert resp.status_code == 401


def test_moves_404s_for_unknown_company():
    resp = client.get("/companies/does-not-exist/moves", params={"role": "Sales"})

    assert resp.status_code == 404


def test_moves_are_scoped_to_their_own_company_row_level_security():
    """Row-level security: company A's moves must never be readable
    through company B's id, even though both share the same process-wide
    store (same pattern as test_kpi_trend.py's and test_members.py's
    row-level-security tests)."""
    company_a = _create_company("Acme Inc")
    company_b = _create_company("Beta Co")
    record_move(company_a["id"], "Sales", "kpi", "Acme-only move", 9.0)

    resp = client.get(f"/companies/{company_b['id']}/moves", params={"role": "Sales"})

    assert resp.status_code == 200
    assert resp.json()["moves"] == []


# ---------------------------------------------------------------------------
# SD-34: Check off a move
# ---------------------------------------------------------------------------


def test_checking_a_move_marks_it_done_for_the_whole_team():
    """AC: 'Checking a move updates it for the whole team.' Toggling done
    is not per-viewer state — it is a single shared field on the move
    record, so every subsequent read (by anyone) sees the same done=True."""
    company = _create_company()
    move = record_move(company["id"], "Sales", "speed_to_lead", "Call new lead", 9.0)
    assert move.done is False

    resp = client.patch(
        f"/companies/{company['id']}/moves/{move.id}", json={"done": True}
    )

    assert resp.status_code == 200
    assert resp.json()["done"] is True

    # A second, independent read (simulating a different teammate) sees the
    # same done state — it was updated for the whole team, not just the
    # caller.
    list_resp = client.get(f"/companies/{company['id']}/moves", params={"role": "Sales"})
    assert list_resp.json()["moves"][0]["done"] is True


def test_a_move_can_be_unchecked_again():
    company = _create_company()
    move = record_move(company["id"], "Sales", "speed_to_lead", "Call new lead", 9.0)

    client.patch(f"/companies/{company['id']}/moves/{move.id}", json={"done": True})
    resp = client.patch(f"/companies/{company['id']}/moves/{move.id}", json={"done": False})

    assert resp.status_code == 200
    assert resp.json()["done"] is False


def test_checking_a_move_requires_authentication():
    company = _create_company()
    move = record_move(company["id"], "Sales", "speed_to_lead", "Call new lead", 9.0)
    app.dependency_overrides.pop(require_ainative_user, None)

    resp = client.patch(
        f"/companies/{company['id']}/moves/{move.id}", json={"done": True}
    )

    assert resp.status_code == 401


def test_checking_a_move_404s_for_unknown_company():
    resp = client.patch(
        "/companies/does-not-exist/moves/does-not-exist", json={"done": True}
    )

    assert resp.status_code == 404


def test_checking_a_move_404s_for_unknown_move():
    company = _create_company()

    resp = client.patch(
        f"/companies/{company['id']}/moves/does-not-exist", json={"done": True}
    )

    assert resp.status_code == 404


def test_set_move_done_returns_none_for_an_unknown_move():
    """Direct store-level coverage: set_move_done's own not-found branch.
    The HTTP router 404s before ever reaching this, since it checks
    get_move first -- so this guard is only exercised by calling the
    store function directly, same as app/stores/alerts.py's
    set_alert_status."""
    company = _create_company()

    result = set_move_done(company["id"], "does-not-exist", True)

    assert result is None


def test_checking_a_move_is_scoped_to_its_own_company_row_level_security():
    """A move cannot be toggled through another company's id, even though
    both companies' moves share the same process-wide store."""
    company_a = _create_company("Acme Inc")
    company_b = _create_company("Beta Co")
    move = record_move(company_a["id"], "Sales", "kpi", "Acme-only move", 9.0)

    resp = client.patch(
        f"/companies/{company_b['id']}/moves/{move.id}", json={"done": True}
    )

    assert resp.status_code == 404
    # The move itself is untouched.
    assert moves_store[company_a["id"]][move.id].done is False


def test_a_person_can_add_their_own_move():
    """AC: 'A person can add their own move.'"""
    company = _create_company()

    resp = client.post(
        f"/companies/{company['id']}/moves",
        json={"role": "Sales", "kpi": "speed_to_lead", "title": "Call new lead"},
    )

    assert resp.status_code == 201
    body = resp.json()
    assert body["role"] == "Sales"
    assert body["kpi"] == "speed_to_lead"
    assert body["title"] == "Call new lead"
    assert body["done"] is False

    # The new move shows up in that role's list.
    list_resp = client.get(f"/companies/{company['id']}/moves", params={"role": "Sales"})
    titles = [m["title"] for m in list_resp.json()["moves"]]
    assert "Call new lead" in titles


def test_adding_a_move_requires_authentication():
    company = _create_company()
    app.dependency_overrides.pop(require_ainative_user, None)

    resp = client.post(
        f"/companies/{company['id']}/moves",
        json={"role": "Sales", "kpi": "speed_to_lead", "title": "Call new lead"},
    )

    assert resp.status_code == 401


def test_adding_a_move_404s_for_unknown_company():
    resp = client.post(
        "/companies/does-not-exist/moves",
        json={"role": "Sales", "kpi": "speed_to_lead", "title": "Call new lead"},
    )

    assert resp.status_code == 404
