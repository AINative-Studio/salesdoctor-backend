"""SD-80a: As an owner, I want to invite my investor and remove their
access at any time, so that sharing is mine to control.

Scope for this story only (gap-analysis split, docs/gap-analysis.md
"Proposed splits" -> SD-80a): invite/list/revoke an investor, scoped to one
company, and prove revocation ends access immediately. Per-section
visibility scoping is SD-80b, not built here.
"""
from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.main import app
from app.stores.companies import companies_store
from app.stores.investors import investors_store, is_active_investor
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

OTHER_USER = {
    "status": "READY",
    "email": "someone-else@example.com",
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
    members_store.clear()
    investors_store.clear()
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    members_store.clear()
    investors_store.clear()


def _create_company(name="Acme Inc"):
    resp = client.post("/companies", json={"name": name})
    assert resp.status_code == 201
    return resp.json()


def test_owner_can_invite_an_investor_by_email():
    company = _create_company()

    resp = client.post(
        f"/companies/{company['id']}/investors",
        json={"email": "investor@fund.com"},
    )

    assert resp.status_code == 201
    body = resp.json()
    assert body["email"] == "investor@fund.com"
    assert "id" in body


def test_invited_investor_appears_in_the_company_investor_list():
    company = _create_company()
    client.post(
        f"/companies/{company['id']}/investors",
        json={"email": "investor@fund.com"},
    )

    resp = client.get(f"/companies/{company['id']}/investors")

    assert resp.status_code == 200
    emails = {inv["email"] for inv in resp.json()["investors"]}
    assert "investor@fund.com" in emails


def test_invite_requires_authentication():
    company = _create_company()
    app.dependency_overrides.pop(require_ainative_user, None)

    resp = client.post(
        f"/companies/{company['id']}/investors",
        json={"email": "investor@fund.com"},
    )

    assert resp.status_code == 401


def test_invite_404s_for_unknown_company():
    resp = client.post(
        "/companies/does-not-exist/investors",
        json={"email": "investor@fund.com"},
    )
    assert resp.status_code == 404


def test_only_a_company_member_can_invite_an_investor():
    company = _create_company()

    global _current_user
    _current_user = OTHER_USER
    try:
        resp = client.post(
            f"/companies/{company['id']}/investors",
            json={"email": "investor@fund.com"},
        )
    finally:
        _current_user = OWNER

    assert resp.status_code == 403


def test_invite_rejects_an_invalid_email():
    company = _create_company()

    resp = client.post(
        f"/companies/{company['id']}/investors",
        json={"email": "not-an-email"},
    )

    assert resp.status_code == 422


def test_owner_can_revoke_investor_access_at_any_time():
    company = _create_company()
    invite_resp = client.post(
        f"/companies/{company['id']}/investors",
        json={"email": "investor@fund.com"},
    )
    investor_id = invite_resp.json()["id"]

    resp = client.delete(f"/companies/{company['id']}/investors/{investor_id}")

    assert resp.status_code == 204
    listed = client.get(f"/companies/{company['id']}/investors").json()["investors"]
    assert all(inv["id"] != investor_id for inv in listed)


def test_revoked_investor_immediately_loses_read_access():
    """AC: 'Access can be removed at any time' — revocation must be
    effective immediately, checked live, not cached from invite time."""
    company = _create_company()
    invite_resp = client.post(
        f"/companies/{company['id']}/investors",
        json={"email": "investor@fund.com"},
    )
    investor_id = invite_resp.json()["id"]

    assert is_active_investor(company["id"], "investor@fund.com") is True

    client.delete(f"/companies/{company['id']}/investors/{investor_id}")

    assert is_active_investor(company["id"], "investor@fund.com") is False


def test_revoke_404s_for_unknown_investor():
    company = _create_company()

    resp = client.delete(f"/companies/{company['id']}/investors/does-not-exist")

    assert resp.status_code == 404


def test_only_a_company_member_can_revoke_an_investor():
    company = _create_company()
    invite_resp = client.post(
        f"/companies/{company['id']}/investors",
        json={"email": "investor@fund.com"},
    )
    investor_id = invite_resp.json()["id"]

    global _current_user
    _current_user = OTHER_USER
    try:
        resp = client.delete(
            f"/companies/{company['id']}/investors/{investor_id}"
        )
    finally:
        _current_user = OWNER

    assert resp.status_code == 403


def test_investor_access_is_scoped_to_its_own_company_row_level_security():
    """Row-level security: an investor invited into company A must never
    appear when listing company B's investors, and must never read as
    active for company B, even though both live in the same process-wide
    store. This is the inverted-tenant case flagged in the gap analysis
    (SD-80/82/84): the investor reads across a company boundary by design,
    so isolation must be proven explicitly here, not assumed from the
    normal single-tenant member pattern.
    """
    company_a = _create_company("Acme Inc")
    company_b = _create_company("Beta Co")

    client.post(
        f"/companies/{company_a['id']}/investors",
        json={"email": "shared-investor@fund.com"},
    )

    listed_b = client.get(f"/companies/{company_b['id']}/investors").json()
    emails_b = {inv["email"] for inv in listed_b["investors"]}
    assert "shared-investor@fund.com" not in emails_b

    assert is_active_investor(company_a["id"], "shared-investor@fund.com") is True
    assert is_active_investor(company_b["id"], "shared-investor@fund.com") is False


def test_list_investors_requires_authentication():
    company = _create_company()
    app.dependency_overrides.pop(require_ainative_user, None)

    resp = client.get(f"/companies/{company['id']}/investors")

    assert resp.status_code == 401
