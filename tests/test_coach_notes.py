"""SD-84: As Paul, I want private coach notes per company, so that my
advice stays mine.

Acceptance criteria (issue #91):
- A note is visible only to Right Side Capital.
- A company cannot read it.

This is the inverted-RLS case the gap analysis flags alongside SD-80/82
(docs/gap-analysis.md): Right Side Capital (Paul, reading as a live
invited investor per SD-80a/81's precedent) can read a company's private
coach notes, and the company itself — including its owner/member — is
explicitly denied, which is the opposite of every other "numbers" read
path in this repo (those grant members first, investors second). The
isolation test below is the deliverable, not an afterthought: it proves
a company member can never read or write notes regardless of role, and
that a note written on one company is never reachable through another
company's id.
"""
from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.main import app
from app.stores.coach_notes import coach_notes_store
from app.stores.companies import companies_store
from app.stores.investors import investors_store
from app.stores.members import members_store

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

PAUL = {
    "status": "READY",
    "email": "paul@rightsidecapital.example.com",
    "user_id": "33333333-3333-3333-3333-333333333333",
    "project_id": "proj-1",
    "organization_id": "org-1",
    "auth_method": "api_key",
    "tier": "pro",
    "role": "user",
}

STRANGER = {
    "status": "READY",
    "email": "stranger@example.com",
    "user_id": "44444444-4444-4444-4444-444444444444",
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
    members_store.clear()
    investors_store.clear()
    coach_notes_store.clear()
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    members_store.clear()
    investors_store.clear()
    coach_notes_store.clear()


def _create_company(name="Acme Inc"):
    resp = client.post("/companies", json={"name": name})
    assert resp.status_code == 201
    return resp.json()


def _invite_investor(company_id, email=PAUL["email"]):
    resp = client.post(f"/companies/{company_id}/investors", json={"email": email})
    assert resp.status_code == 201
    return resp.json()


def test_invited_investor_can_add_a_private_coach_note():
    global _current_user
    company = _create_company()
    _invite_investor(company["id"])

    _current_user = PAUL
    resp = client.post(
        f"/portfolio/companies/{company['id']}/notes",
        json={"text": "Founder is avoiding the churn conversation."},
    )

    assert resp.status_code == 201
    body = resp.json()
    assert body["text"] == "Founder is avoiding the churn conversation."
    assert body["author_email"] == PAUL["email"]


def test_invited_investor_can_read_notes_they_added():
    """AC: 'A note is visible only to Right Side Capital.'"""
    global _current_user
    company = _create_company()
    _invite_investor(company["id"])

    _current_user = PAUL
    client.post(
        f"/portfolio/companies/{company['id']}/notes",
        json={"text": "Watch the sales hiring plan."},
    )

    resp = client.get(f"/portfolio/companies/{company['id']}/notes")

    assert resp.status_code == 200
    texts = {n["text"] for n in resp.json()["notes"]}
    assert "Watch the sales hiring plan." in texts


def test_company_owner_cannot_read_coach_notes():
    """AC: 'A company cannot read it.' The owner is a member of their own
    company (SD-05's Executive role) — explicitly denied here, which is
    the inversion of every other numbers endpoint in this repo."""
    global _current_user
    company = _create_company()
    _invite_investor(company["id"])

    _current_user = PAUL
    client.post(
        f"/portfolio/companies/{company['id']}/notes",
        json={"text": "Confidential coaching note."},
    )

    _current_user = OWNER
    resp = client.get(f"/portfolio/companies/{company['id']}/notes")

    assert resp.status_code == 403


def test_company_owner_cannot_add_a_coach_note():
    global _current_user
    company = _create_company()
    _invite_investor(company["id"])

    _current_user = OWNER
    resp = client.post(
        f"/portfolio/companies/{company['id']}/notes",
        json={"text": "Should not be allowed."},
    )

    assert resp.status_code == 403


def test_unrelated_authenticated_user_cannot_read_or_write_notes():
    global _current_user
    company = _create_company()
    _invite_investor(company["id"])

    _current_user = STRANGER
    read_resp = client.get(f"/portfolio/companies/{company['id']}/notes")
    write_resp = client.post(
        f"/portfolio/companies/{company['id']}/notes",
        json={"text": "Should not be allowed."},
    )

    assert read_resp.status_code == 403
    assert write_resp.status_code == 403


def test_revoked_investor_immediately_loses_note_access():
    """Checked live via is_active_investor on every request, same
    guarantee as test_investors.py's and
    test_kpi_trend_investor_access.py's revoke tests."""
    global _current_user
    company = _create_company()
    investor = _invite_investor(company["id"])

    _current_user = PAUL
    assert (
        client.get(f"/portfolio/companies/{company['id']}/notes").status_code == 200
    )

    _current_user = OWNER
    revoke_resp = client.delete(
        f"/companies/{company['id']}/investors/{investor['id']}"
    )
    assert revoke_resp.status_code == 204

    _current_user = PAUL
    resp = client.get(f"/portfolio/companies/{company['id']}/notes")

    assert resp.status_code == 403


def test_notes_are_scoped_to_their_own_company_row_level_security():
    """Row-level security: a note written on company A must never be
    readable through company B's id, even for the same investor invited
    into both companies. This is the deliverable per
    .ainative/rules/code-quality.md, not an afterthought."""
    global _current_user
    company_a = _create_company("Acme Inc")
    company_b = _create_company("Beta Co")
    _invite_investor(company_a["id"])
    _invite_investor(company_b["id"])

    _current_user = PAUL
    client.post(
        f"/portfolio/companies/{company_a['id']}/notes",
        json={"text": "Note about Acme only."},
    )

    resp_b = client.get(f"/portfolio/companies/{company_b['id']}/notes")

    assert resp_b.status_code == 200
    texts_b = {n["text"] for n in resp_b.json()["notes"]}
    assert "Note about Acme only." not in texts_b


def test_investor_invited_only_into_company_a_cannot_read_company_b_notes():
    """Further RLS proof: an investor who is active on company A but was
    never invited into company B gets 403 on company B's notes, not an
    empty list — the access check itself is company-scoped, not just the
    data returned."""
    global _current_user
    company_a = _create_company("Acme Inc")
    company_b = _create_company("Beta Co")
    _invite_investor(company_a["id"])

    _current_user = PAUL
    resp = client.get(f"/portfolio/companies/{company_b['id']}/notes")

    assert resp.status_code == 403


def test_notes_require_authentication():
    company = _create_company()
    app.dependency_overrides.pop(require_ainative_user, None)

    resp = client.get(f"/portfolio/companies/{company['id']}/notes")

    assert resp.status_code == 401


def test_notes_404_for_unknown_company_before_access_check():
    resp = client.get("/portfolio/companies/does-not-exist/notes")
    assert resp.status_code == 404


def test_create_note_rejects_empty_text():
    global _current_user
    company = _create_company()
    _invite_investor(company["id"])

    _current_user = PAUL
    resp = client.post(
        f"/portfolio/companies/{company['id']}/notes",
        json={"text": ""},
    )

    assert resp.status_code == 422
