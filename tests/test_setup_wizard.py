"""SD-62a: As a new company, I want a guided setup flow with clear steps,
so that I know what's left before I'm live.

This is the proposed split's foundational half (docs/gap-analysis.md →
Proposed splits → SD-62a "Guided setup wizard shell and navigation",
2pts). SD-62b ("Wire each setup step to its dependency") is an explicit,
noted follow-up — out of scope here.

Acceptance criteria (SD-62a only):
- A wizard shows the ordered steps (connect tools, First Read, three
  changes, KPIs, monitoring) with current position and completion state.
- Navigating between completed steps doesn't lose progress.
- The shell itself has no dependency on any individual step's data being
  ready.

Endpoint: GET /companies/{id}/setup/wizard

"Code to reuse": SD-63's app/stores/setup_progress.py already supplies the
fixed step vocabulary (SetupStep/STEP_ORDER) and per-company completion
storage (setup_progress_store, get_completed_steps, mark_step_complete).
This story is purely a read-side composition on top of that existing
store — it adds no new persistence and no per-step side effects, so it has
no dependency on any individual step's backing logic (SD-49/50/51, or the
connect-tools/monitoring steps) actually working yet. That wiring is
SD-62b.

DoD:
- Starts with a failing test (this file's red commit).
- Read-only connectors: N/A — no external connector is touched by this
  endpoint; it only composes SD-63's own in-process store.
- No AI arithmetic: "current step" is a plain first-incomplete-in-order
  lookup over caller-supplied step keys; nothing here is computed or
  inferred by a model.
- Row-level security test passes: one company's wizard state can never be
  read through another company's id (see
  test_setup_wizard_is_scoped_to_its_own_company_row_level_security).
"""
from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.main import app
from app.stores.companies import companies_store
from app.stores.setup_progress import setup_progress_store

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
    setup_progress_store.clear()
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    setup_progress_store.clear()


def _create_company(name: str = "Acme Inc") -> str:
    resp = client.post("/companies", json={"name": name})
    return resp.json()["id"]


def test_wizard_returns_200():
    company_id = _create_company()
    resp = client.get("/companies/" + company_id + "/setup/wizard")
    assert resp.status_code == 200


def test_wizard_shows_every_step_in_fixed_order_for_a_brand_new_company():
    """AC: the wizard shows the ordered steps — connect tools, First Read,
    three changes, KPIs, monitoring — regardless of whether any step's own
    backing story has run yet (no dependency on step data being ready)."""
    company_id = _create_company()
    resp = client.get("/companies/" + company_id + "/setup/wizard")
    body = resp.json()

    assert [s["step"] for s in body["steps"]] == [
        "connect_tools",
        "first_read",
        "three_changes",
        "kpis",
        "monitoring",
    ]
    assert all(s["completed"] is False for s in body["steps"])


def test_wizard_current_step_is_the_first_incomplete_step():
    company_id = _create_company()
    resp = client.get("/companies/" + company_id + "/setup/wizard")
    assert resp.json()["current_step"] == "connect_tools"


def test_wizard_current_step_advances_as_steps_complete():
    company_id = _create_company()
    client.patch(
        "/companies/" + company_id + "/setup", json={"step": "connect_tools"}
    )

    resp = client.get("/companies/" + company_id + "/setup/wizard")
    body = resp.json()

    assert body["current_step"] == "first_read"
    completed_flags = {s["step"]: s["completed"] for s in body["steps"]}
    assert completed_flags["connect_tools"] is True
    assert completed_flags["first_read"] is False


def test_wizard_navigating_between_completed_steps_does_not_lose_progress():
    """AC: navigating between completed steps doesn't lose progress —
    proven by finishing two steps out of order, then re-reading the wizard
    (simulating navigation) and confirming both stay marked complete."""
    company_id = _create_company()
    client.patch(
        "/companies/" + company_id + "/setup", json={"step": "connect_tools"}
    )
    client.patch("/companies/" + company_id + "/setup", json={"step": "kpis"})

    # Re-reading the wizard twice simulates navigating back and forth.
    client.get("/companies/" + company_id + "/setup/wizard")
    resp = client.get("/companies/" + company_id + "/setup/wizard")
    completed_flags = {s["step"]: s["completed"] for s in resp.json()["steps"]}

    assert completed_flags["connect_tools"] is True
    assert completed_flags["kpis"] is True
    assert completed_flags["first_read"] is False
    assert completed_flags["three_changes"] is False
    assert completed_flags["monitoring"] is False


def test_wizard_current_step_is_none_once_every_step_is_complete():
    company_id = _create_company()
    for step in ["connect_tools", "first_read", "three_changes", "kpis", "monitoring"]:
        client.patch("/companies/" + company_id + "/setup", json={"step": step})

    resp = client.get("/companies/" + company_id + "/setup/wizard")
    body = resp.json()

    assert body["current_step"] is None
    assert all(s["completed"] is True for s in body["steps"])


def test_wizard_404s_for_an_unknown_company():
    resp = client.get("/companies/does-not-exist/setup/wizard")
    assert resp.status_code == 404


def test_wizard_requires_authentication():
    company_id = _create_company()
    app.dependency_overrides.pop(require_ainative_user, None)
    resp = client.get("/companies/" + company_id + "/setup/wizard")
    assert resp.status_code == 401


def test_wizard_is_scoped_to_its_own_company_row_level_security():
    """A step finished for company A must never show up as completed in
    company B's wizard view — the row-level-security guarantee this
    story's DoD requires."""
    global _current_user
    company_a = _create_company("Acme Inc")

    _current_user = OTHER_USER
    company_b = _create_company("Beta Co")
    _current_user = OWNER

    client.patch(
        "/companies/" + company_a + "/setup", json={"step": "connect_tools"}
    )

    resp_b = client.get("/companies/" + company_b + "/setup/wizard")
    body_b = resp_b.json()
    assert all(s["completed"] is False for s in body_b["steps"])
    assert body_b["current_step"] == "connect_tools"

    resp_a = client.get("/companies/" + company_a + "/setup/wizard")
    body_a = resp_a.json()
    assert body_a["current_step"] == "first_read"
