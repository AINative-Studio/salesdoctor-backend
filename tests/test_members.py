"""SD-05: As an owner, I want to invite teammates by email and set their
role, so that the CEO, Sales, Marketing, CS and Ops can all use it.
"""
from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.main import app
from app.stores.companies import companies_store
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
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    members_store.clear()


def _create_company(name="Acme Inc"):
    resp = client.post("/companies", json={"name": name})
    assert resp.status_code == 201
    return resp.json()


def test_creating_a_company_makes_the_creator_an_executive_member():
    company = _create_company()

    resp = client.get(f"/companies/{company['id']}/members")

    assert resp.status_code == 200
    members = resp.json()["members"]
    assert len(members) == 1
    assert members[0]["email"] == OWNER["email"]
    assert members[0]["user_id"] == OWNER["user_id"]
    assert members[0]["role"] == "Executive"


def test_list_members_requires_authentication():
    company = _create_company()
    app.dependency_overrides.pop(require_ainative_user, None)

    resp = client.get(f"/companies/{company['id']}/members")

    assert resp.status_code == 401


def test_list_members_404s_for_unknown_company():
    resp = client.get("/companies/does-not-exist/members")
    assert resp.status_code == 404


def test_owner_can_invite_a_teammate_by_email():
    company = _create_company()

    resp = client.post(
        f"/companies/{company['id']}/members",
        json={"email": "sales-lead@example.com", "role": "Sales"},
    )

    assert resp.status_code == 201
    body = resp.json()
    assert body["email"] == "sales-lead@example.com"
    assert body["role"] == "Sales"

    listed = client.get(f"/companies/{company['id']}/members").json()["members"]
    emails = {m["email"] for m in listed}
    assert "sales-lead@example.com" in emails


def test_invite_rejects_a_role_outside_the_fixed_enum():
    company = _create_company()

    resp = client.post(
        f"/companies/{company['id']}/members",
        json={"email": "random@example.com", "role": "Astronaut"},
    )

    assert resp.status_code == 422


def test_role_can_be_changed_later():
    company = _create_company()
    invite_resp = client.post(
        f"/companies/{company['id']}/members",
        json={"email": "sales-lead@example.com", "role": "Sales"},
    )
    member_id = invite_resp.json()["id"]

    patch_resp = client.patch(
        f"/companies/{company['id']}/members/{member_id}",
        json={"role": "Marketing"},
    )

    assert patch_resp.status_code == 200
    assert patch_resp.json()["role"] == "Marketing"

    listed = client.get(f"/companies/{company['id']}/members").json()["members"]
    changed = next(m for m in listed if m["id"] == member_id)
    assert changed["role"] == "Marketing"


def test_patch_rejects_a_role_outside_the_fixed_enum():
    company = _create_company()
    invite_resp = client.post(
        f"/companies/{company['id']}/members",
        json={"email": "sales-lead@example.com", "role": "Sales"},
    )
    member_id = invite_resp.json()["id"]

    resp = client.patch(
        f"/companies/{company['id']}/members/{member_id}",
        json={"role": "Astronaut"},
    )

    assert resp.status_code == 422


def test_patch_404s_for_unknown_member():
    company = _create_company()

    resp = client.patch(
        f"/companies/{company['id']}/members/does-not-exist",
        json={"role": "Marketing"},
    )

    assert resp.status_code == 404


def test_member_list_is_scoped_to_its_own_company_row_level_security():
    """Row-level security: a member invited into company A must never appear
    when listing company B's members, even though both live in the same
    process-wide store.
    """
    company_a = _create_company("Acme Inc")
    company_b = _create_company("Beta Co")

    client.post(
        f"/companies/{company_a['id']}/members",
        json={"email": "a-only@example.com", "role": "Sales"},
    )

    members_b = client.get(f"/companies/{company_b['id']}/members").json()["members"]
    emails_b = {m["email"] for m in members_b}
    assert "a-only@example.com" not in emails_b


def test_only_a_company_member_can_change_a_role():
    company = _create_company()

    global _current_user
    _current_user = OTHER_USER
    try:
        resp = client.patch(
            f"/companies/{company['id']}/members/{company['id']}",
            json={"role": "Marketing"},
        )
    finally:
        _current_user = OWNER

    assert resp.status_code == 403
