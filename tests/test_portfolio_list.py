"""SD-82b: As an investor, I want a portfolio view of the companies that
invited me, so that I see them together.

Acceptance criteria (issue #89, narrowed per docs/gap-analysis.md's
"Proposed splits" -> SD-82b, 1pt, depends on SD-82a):
- `GET /portfolio` returns only companies that invited the calling
  investor, with each one's current status.
- An investor with zero invitations sees an empty list, not an error.

"Code to reuse": SD-82a's `companies_invited_into(email)`
(app/stores/investors.py) is the row-level security policy this endpoint
reads through -- re-verified still on `main` before starting this story
(see PR description). This story adds no new RLS logic of its own; it is
a thin read endpoint over that already-proven policy, same shape as
SD-83's `GET /portfolio/trends` (app/routers/portfolio.py), which also
calls `companies_invited_into` directly.

"Status" is not defined anywhere on the issue or the gap analysis beyond
"current status" -- rather than inventing a new stored field, this reuses
the one status concept the repo already derives: SD-62/63's guided-setup
step vocabulary (app/stores/setup_progress.py). A company that has
finished every step is "live"; otherwise it is "setting_up". This is a
deterministic derivation from already-stored facts, not an AI call and
not a new fabricated concept (code-quality.md: "no AI arithmetic",
"never fabricate").

Row-level security note: this is the same inverted-tenant case SD-80a/
SD-81/SD-82a/SD-83/SD-84 call out -- an investor reads across company
boundaries by invitation, the opposite of the normal single-tenant
pattern SD-04 tests for. Per code-quality.md, the isolation test is the
deliverable, not an afterthought:
  1. An investor sees only companies that invited them, never others
     (test_portfolio_lists_only_companies_that_invited_the_investor).
  2. Two investors never see each other's portfolios, even with an
     overlapping shared company
     (test_two_investors_never_see_each_others_portfolios_row_level_security).
  3. Revocation removes the company from the very next request
     (test_revoked_investor_no_longer_sees_company_in_portfolio).
  4. A company member who is not an invited investor sees no portfolio
     just from being a member (test_company_member_without_invitation_sees_empty_portfolio).
  5. Zero invitations is a valid empty list, not an error
     (test_investor_with_no_invitations_sees_empty_list).
"""
from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.main import app
from app.stores.companies import companies_store
from app.stores.investors import investors_store
from app.stores.members import members_store
from app.stores.setup_progress import SetupStep, mark_step_complete, setup_progress_store

client = TestClient(app)

INVESTOR_X = {
    "status": "READY",
    "email": "investor-x@fund.com",
    "user_id": "33333333-3333-3333-3333-333333333333",
    "project_id": "proj-1",
    "organization_id": "org-1",
    "auth_method": "api_key",
    "tier": "pro",
    "role": "user",
}

INVESTOR_Y = {
    "status": "READY",
    "email": "investor-y@fund.com",
    "user_id": "55555555-5555-5555-5555-555555555555",
    "project_id": "proj-1",
    "organization_id": "org-1",
    "auth_method": "api_key",
    "tier": "pro",
    "role": "user",
}

_current_user = INVESTOR_X


def _override_verified_user():
    return _current_user


def setup_function():
    global _current_user
    _current_user = INVESTOR_X
    companies_store.clear()
    members_store.clear()
    investors_store.clear()
    setup_progress_store.clear()
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    members_store.clear()
    investors_store.clear()
    setup_progress_store.clear()


def _make_company(company_id: str, name: str) -> None:
    companies_store[company_id] = {
        "id": company_id,
        "name": name,
        "owner_user_id": "owner",
        "owner_email": "owner@example.com",
    }


def _invite(company_id: str, email: str) -> str:
    investor_id = f"inv-{company_id}-{email}"
    investors_store.setdefault(company_id, {})[investor_id] = {
        "id": investor_id,
        "email": email,
        "invited_by_user_id": "owner",
    }
    return investor_id


def test_portfolio_lists_only_companies_that_invited_the_investor():
    _make_company("company-a", "Acme Inc")
    _make_company("company-b", "Beta Co")
    _make_company("company-c", "Gamma LLC")
    _invite("company-a", "investor-x@fund.com")
    _invite("company-c", "investor-x@fund.com")
    # company-b never invites this investor.

    resp = client.get("/portfolio")

    assert resp.status_code == 200
    body = resp.json()
    ids = {c["id"] for c in body["companies"]}
    assert ids == {"company-a", "company-c"}
    assert "company-b" not in ids


def test_investor_with_no_invitations_sees_empty_list():
    _make_company("company-a", "Acme Inc")

    resp = client.get("/portfolio")

    assert resp.status_code == 200
    assert resp.json() == {"companies": []}


def test_two_investors_never_see_each_others_portfolios_row_level_security():
    global _current_user
    _make_company("company-a", "Acme Inc")
    _make_company("company-b", "Beta Co")
    _make_company("company-c", "Shared Co")

    _invite("company-a", "investor-x@fund.com")
    _invite("company-b", "investor-y@fund.com")
    _invite("company-c", "investor-x@fund.com")
    _invite("company-c", "investor-y@fund.com")

    _current_user = INVESTOR_X
    x_ids = {c["id"] for c in client.get("/portfolio").json()["companies"]}

    _current_user = INVESTOR_Y
    y_ids = {c["id"] for c in client.get("/portfolio").json()["companies"]}

    assert x_ids == {"company-a", "company-c"}
    assert y_ids == {"company-b", "company-c"}
    assert "company-b" not in x_ids
    assert "company-a" not in y_ids


def test_revoked_investor_no_longer_sees_company_in_portfolio():
    _make_company("company-a", "Acme Inc")
    investor_id = _invite("company-a", "investor-x@fund.com")

    first = client.get("/portfolio")
    assert {c["id"] for c in first.json()["companies"]} == {"company-a"}

    del investors_store["company-a"][investor_id]

    second = client.get("/portfolio")
    assert second.json()["companies"] == []


def test_company_member_without_invitation_sees_empty_portfolio():
    """Membership (the normal, non-inverted case) grants no cross-company
    investor view by itself -- membership and investor invitation are
    deliberately distinct, unrelated grants (same guarantee SD-82a proved
    at the store layer; re-proven here at the endpoint)."""
    global _current_user
    _make_company("company-a", "Acme Inc")
    members_store["company-a"] = {
        "m1": {"id": "m1", "user_id": "u9", "email": "investor-x@fund.com", "role": "Executive"}
    }
    _current_user = INVESTOR_X

    resp = client.get("/portfolio")

    assert resp.json() == {"companies": []}


def test_portfolio_entries_report_setup_status():
    """'Status' (AC: "with each one's current status") is derived from
    the existing guided-setup step vocabulary (SD-62/63), not a new
    fabricated field: a company that has finished every setup step is
    "live"; one that hasn't is "setting_up"."""
    _make_company("company-a", "Acme Inc")
    _make_company("company-b", "Beta Co")
    _invite("company-a", "investor-x@fund.com")
    _invite("company-b", "investor-x@fund.com")
    for step in SetupStep:
        mark_step_complete("company-a", step.value)
    # company-b has not completed any setup steps.

    resp = client.get("/portfolio")

    statuses = {c["id"]: c["status"] for c in resp.json()["companies"]}
    assert statuses["company-a"] == "live"
    assert statuses["company-b"] == "setting_up"
