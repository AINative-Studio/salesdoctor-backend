"""SD-81: As Paul (an invited investor), I want read-only access to a
company's numbers, so that I can see how investor sharing works.

Acceptance criteria (issue #88): Paul signs in and sees the company's
numbers, and can change nothing.

Scope note: the issue's "Code to reuse" says "Build new (depends on
SD-80). None found... no separate endpoint" — this is SD-80a's invite
mechanism (`app/routers/investors.py`, `is_active_investor`) exercised
against a real read endpoint, not a new endpoint of its own.

Gap found exercising SD-80a for real: every existing "numbers" endpoint
(kpi_trend, metrics/funnel, metrics/enterprise-outliers) is gated only by
`require_ainative_user` — ANY authenticated AINative user can already
read ANY company's numbers by id, whether or not they are a member or an
invited investor. SD-80a only ever tested the invite/revoke roster
mechanics (test_investors.py), never that the roster actually controls a
real read. This story closes that gap on the canonical numbers endpoint
named in SD-22 (GET /companies/{id}/kpis/{kpi}/trend): an unrelated
authenticated user is rejected; a company member keeps reading (no
regression); an actively-invited investor reads; a revoked investor
immediately loses that read, re-checked live each request, not cached
from invite time. The other numbers endpoints (funnel,
enterprise-outliers) are explicitly NOT touched here — see this story's
PR description for why that is follow-up, not silently absorbed scope.
"""
from datetime import date

from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.main import app
from app.stores.companies import companies_store
from app.stores.investors import investors_store
from app.stores.kpi_history import kpi_history_store, record_reading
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

INVESTOR = {
    "status": "READY",
    "email": "paul@investor.example.com",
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
    kpi_history_store.clear()
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    members_store.clear()
    investors_store.clear()
    kpi_history_store.clear()


def _create_company(name="Acme Inc"):
    resp = client.post("/companies", json={"name": name})
    assert resp.status_code == 201
    return resp.json()


def _invite_investor(company_id, email=INVESTOR["email"]):
    resp = client.post(f"/companies/{company_id}/investors", json={"email": email})
    assert resp.status_code == 201
    return resp.json()


def test_owner_member_can_still_read_kpi_numbers_no_regression():
    company = _create_company()
    record_reading(company["id"], "mrr", date(2026, 12, 14), 12_000.0)

    resp = client.get(f"/companies/{company['id']}/kpis/mrr/trend")

    assert resp.status_code == 200
    assert resp.json()["readings"][0]["value"] == 12_000.0


def test_unrelated_authenticated_user_cannot_read_company_numbers():
    """The real gap: being signed in is not enough. Only a member or an
    active invited investor may read a company's numbers."""
    global _current_user
    company = _create_company()
    record_reading(company["id"], "mrr", date(2026, 12, 14), 12_000.0)

    _current_user = STRANGER
    resp = client.get(f"/companies/{company['id']}/kpis/mrr/trend")

    assert resp.status_code == 403


def test_invited_investor_can_read_the_company_numbers():
    """AC: 'Paul signs in and sees the company's numbers.'"""
    global _current_user
    company = _create_company()
    record_reading(company["id"], "mrr", date(2026, 12, 14), 12_000.0)
    _invite_investor(company["id"])

    _current_user = INVESTOR
    resp = client.get(f"/companies/{company['id']}/kpis/mrr/trend")

    assert resp.status_code == 200
    assert resp.json()["readings"][0]["value"] == 12_000.0


def test_revoked_investor_immediately_loses_read_access():
    """Checked live via is_active_investor on every request, not cached
    from invite time (same guarantee as test_investors.py's revoke test,
    now proven against a real read endpoint)."""
    global _current_user
    company = _create_company()
    record_reading(company["id"], "mrr", date(2026, 12, 14), 12_000.0)
    investor = _invite_investor(company["id"])

    _current_user = INVESTOR
    assert client.get(f"/companies/{company['id']}/kpis/mrr/trend").status_code == 200

    _current_user = OWNER
    revoke_resp = client.delete(
        f"/companies/{company['id']}/investors/{investor['id']}"
    )
    assert revoke_resp.status_code == 204

    _current_user = INVESTOR
    resp = client.get(f"/companies/{company['id']}/kpis/mrr/trend")

    assert resp.status_code == 403


def test_investor_invited_into_company_a_cannot_read_company_b_row_level_security():
    """Row-level security: an investor's access is scoped to exactly the
    company that invited them, never any other company (same pattern as
    test_investors.py's RLS test, now proven on a real read path)."""
    global _current_user
    company_a = _create_company("Acme Inc")
    company_b = _create_company("Beta Co")
    record_reading(company_b["id"], "mrr", date(2026, 12, 14), 99_000.0)
    _invite_investor(company_a["id"])

    _current_user = INVESTOR
    resp = client.get(f"/companies/{company_b['id']}/kpis/mrr/trend")

    assert resp.status_code == 403


def test_investor_read_access_requires_authentication():
    company = _create_company()
    app.dependency_overrides.pop(require_ainative_user, None)

    resp = client.get(f"/companies/{company['id']}/kpis/mrr/trend")

    assert resp.status_code == 401


def test_trend_still_404s_for_unknown_company_before_access_check():
    resp = client.get("/companies/does-not-exist/kpis/mrr/trend")
    assert resp.status_code == 404


def test_require_section_visible_to_investor_returns_for_a_non_member_non_investor():
    """Direct unit coverage of the private helper's own not-an-active-
    investor branch. In the real request flow this is unreachable
    through the HTTP endpoint -- _require_member_or_active_investor
    already 403s before this helper ever runs, so by the time it's
    called the caller is guaranteed to be a member or an active
    investor. This line only guards a caller who stopped being an active
    investor in the moment between the two checks (e.g. revoked
    concurrently) -- defensive, not reachable through a normal request,
    but still a real branch this function's own logic defines."""
    from app.routers.kpi_trend import _require_section_visible_to_investor

    company = _create_company()
    neither_member_nor_investor = {"email": "nobody@example.com"}

    # Must not raise -- the function simply returns, leaving the caller
    # unrestricted (the caller's own earlier access check, not this
    # helper, is what actually gates a non-member/non-investor).
    _require_section_visible_to_investor(company["id"], "mrr", neither_member_nor_investor)
