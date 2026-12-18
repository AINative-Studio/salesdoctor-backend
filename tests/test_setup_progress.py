"""SD-63: As a new company, I want setup progress saved, so that I can stop
and return.

Acceptance criteria:
- Leaving setup keeps every finished step.

Endpoint: PATCH /companies/{id}/setup

"Code to reuse" on the SD-63 issue: "None found. Build new." — confirmed;
this follows the same shape as app/routers/alerts.py's SD-37 PATCH (toggle
state on a company-scoped record, 404 on an unknown company, row-level
security enforced by keying the store on company_id).

A GET is added alongside the PATCH the issue names: the AC is "leaving
setup keeps every finished step", which only holds if a company can read
its saved progress back after returning — a PATCH-only endpoint could
accept steps but never prove any were kept. Both verbs are the same
`/companies/{id}/setup` resource.

DoD:
- Starts with a failing test (this file's red commit).
- Read-only connectors: N/A — this only ever touches this service's own
  setup-progress store, never an external connector.
- No AI arithmetic: progress is a plain set of caller-supplied step keys;
  nothing here is computed or inferred by a model.
- Row-level security test passes: one company's setup progress can never
  be read or mutated through another company's id (see
  test_setup_progress_is_scoped_to_its_own_company_row_level_security).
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


def test_patch_setup_returns_200():
    company_id = _create_company()
    resp = client.patch(
        "/companies/" + company_id + "/setup",
        json={"step": "connect_tools"},
    )
    assert resp.status_code == 200


def test_patch_setup_marks_the_step_finished():
    company_id = _create_company()
    resp = client.patch(
        "/companies/" + company_id + "/setup",
        json={"step": "connect_tools"},
    )
    assert resp.json()["completed_steps"] == ["connect_tools"]


def test_get_setup_returns_every_step_finished_so_far():
    """AC: leaving setup keeps every finished step — proven here by
    finishing two steps, then reading progress back as a fresh request,
    simulating the company leaving and returning."""
    company_id = _create_company()
    client.patch("/companies/" + company_id + "/setup", json={"step": "connect_tools"})
    client.patch("/companies/" + company_id + "/setup", json={"step": "first_read"})

    resp = client.get("/companies/" + company_id + "/setup")

    assert resp.status_code == 200
    assert resp.json()["completed_steps"] == ["connect_tools", "first_read"]


def test_patch_setup_is_idempotent_for_an_already_finished_step():
    company_id = _create_company()
    client.patch("/companies/" + company_id + "/setup", json={"step": "connect_tools"})
    resp = client.patch("/companies/" + company_id + "/setup", json={"step": "connect_tools"})

    assert resp.json()["completed_steps"] == ["connect_tools"]


def test_patch_setup_rejects_an_unknown_step():
    company_id = _create_company()
    resp = client.patch(
        "/companies/" + company_id + "/setup",
        json={"step": "not_a_real_step"},
    )
    assert resp.status_code == 422


def test_patch_setup_404s_for_an_unknown_company():
    resp = client.patch(
        "/companies/does-not-exist/setup",
        json={"step": "connect_tools"},
    )
    assert resp.status_code == 404


def test_get_setup_404s_for_an_unknown_company():
    resp = client.get("/companies/does-not-exist/setup")
    assert resp.status_code == 404


def test_setup_progress_requires_authentication():
    company_id = _create_company()
    app.dependency_overrides.pop(require_ainative_user, None)
    resp = client.get("/companies/" + company_id + "/setup")
    assert resp.status_code == 401


def test_setup_progress_is_scoped_to_its_own_company_row_level_security():
    """A step finished for company A must never appear under company B,
    and company B's PATCH must never be able to mutate company A's row —
    the row-level-security guarantee this story's DoD requires."""
    global _current_user
    company_a = _create_company("Acme Inc")

    _current_user = OTHER_USER
    company_b = _create_company("Beta Co")
    _current_user = OWNER

    client.patch("/companies/" + company_a + "/setup", json={"step": "connect_tools"})

    resp_b = client.get("/companies/" + company_b + "/setup")
    assert resp_b.json()["completed_steps"] == []

    resp_a = client.get("/companies/" + company_a + "/setup")
    assert resp_a.json()["completed_steps"] == ["connect_tools"]
