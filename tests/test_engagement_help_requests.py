"""SD-54: As Paul, I want to see which companies asked for help, so that
follow-up is warm.

Acceptance criteria (issue #56):
- A list shows company, request and date.
- A company sees only its own requests.

Endpoint:
- GET /engagement/help-requests

"Code to reuse": issue #56 says "None found. Build new. Filtered list
with RLS already required elsewhere (SD-04)." Re-verified against current
main (commit 4c2a6ae, SD-52's merged PR #167): SD-52 landed
`app/stores/help_requests.py` with `help_requests_store` and
`list_help_requests(company_id)` -- this story is a thin cross-company
admin read layer over that already-proven store, same shape as SD-82b's
`GET /portfolio` and SD-83's `GET /portfolio/trends`
(app/routers/portfolio.py), which are also thin read layers over
`companies_invited_into`.

This is Paul's cross-company admin view, not a single company's own
read. Per the issue's own framing ("AINative and Paul see which
companies asked for help") and the precedent set by every other
cross-tenant Paul/admin read in this repo (SD-80a/81/82a/84:
app/routers/kpi_trend.py, app/routers/coach_notes.py,
app/routers/portfolio.py) -- Paul is never a separate global "admin"
flag, he reads as a live invited investor via SD-80a's invite roster
(`app.stores.investors.is_active_investor` /
`app.stores.investors.companies_invited_into`). This endpoint reuses
that exact mechanism: it is scoped to the companies that have invited
the calling identity as an investor, not to a single company_id and not
to an unscoped global flag.

The AC's "a company sees only its own requests" is the same row-level
guarantee `companies_invited_into` already proves for
`GET /portfolio`/`GET /portfolio/trends` -- a company's help requests
only ever appear in this list while that company has a live invitation
for the calling investor's email, and a plain company member (who holds
no investor invitation anywhere) sees an empty list rather than their
own company's requests, because this is an admin-fan-out view, not the
founder-facing `GET /companies/{id}/help-requests` SD-52 already built.

Row-level security tests (code-quality.md: the isolation test is the
deliverable, not an afterthought):
1. An invited investor sees help requests only from companies that
   invited them, never from other companies
   (test_lists_help_requests_only_from_companies_that_invited_the_caller).
2. Two investors never see each other's companies' requests, even with
   disjoint invitations
   (test_two_investors_never_see_each_others_company_help_requests).
3. Revoking an investor's access drops that company's requests from the
   very next request
   (test_revoked_investor_no_longer_sees_that_companys_help_requests).
4. A plain company member who holds no investor invitation anywhere
   sees an empty list, not their own company's requests
   (test_company_member_without_any_invitation_sees_empty_list).
5. The response shows company, request (gap/tool) and date for each
   entry (test_response_shows_company_request_and_date).
6. Zero invitations is a valid empty list, not an error
   (test_investor_with_no_invitations_sees_empty_list).
7. Unauthenticated callers are rejected
   (test_requires_authentication).
"""
from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.main import app
from app.stores.companies import companies_store
from app.stores.help_requests import create_help_request, help_requests_store
from app.stores.investors import investors_store
from app.stores.members import members_store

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
    "user_id": "44444444-4444-4444-4444-444444444444",
    "project_id": "proj-1",
    "organization_id": "org-1",
    "auth_method": "api_key",
    "tier": "pro",
    "role": "user",
}

MEMBER = {
    "status": "READY",
    "email": "founder@acme.com",
    "user_id": "22222222-2222-2222-2222-222222222222",
    "project_id": "proj-1",
    "organization_id": "org-1",
    "auth_method": "api_key",
    "tier": "pro",
    "role": "user",
}


def _override(user: dict):
    def _get_user():
        return user

    app.dependency_overrides[require_ainative_user] = _get_user


def setup_function():
    companies_store.clear()
    help_requests_store.clear()
    investors_store.clear()
    members_store.clear()


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    help_requests_store.clear()
    investors_store.clear()
    members_store.clear()


def _create_company(name: str) -> str:
    _override(MEMBER)
    resp = client.post("/companies", json={"name": name})
    assert resp.status_code == 201
    return resp.json()["id"]


def _invite_investor(company_id: str, email: str) -> None:
    investors_store.setdefault(company_id, {})["inv-" + email] = {
        "id": "inv-" + email,
        "email": email,
        "invited_by_user_id": "owner-1",
        "visible_sections": None,
    }


def _seed_help_request(company_id: str, gap: str = "No churn alerting", tool: str = "Stripe"):
    return create_help_request(
        company_id=company_id,
        requester_user_id=MEMBER["user_id"],
        requester_email=MEMBER["email"],
        gap=gap,
        tool=tool,
    )


def test_requires_authentication():
    app.dependency_overrides.pop(require_ainative_user, None)

    resp = client.get("/engagement/help-requests")

    assert resp.status_code == 401


def test_investor_with_no_invitations_sees_empty_list():
    _override(INVESTOR_X)

    resp = client.get("/engagement/help-requests")

    assert resp.status_code == 200
    assert resp.json() == {"help_requests": []}


def test_company_member_without_any_invitation_sees_empty_list():
    company_id = _create_company("Acme Inc")
    _seed_help_request(company_id)

    _override(MEMBER)
    resp = client.get("/engagement/help-requests")

    assert resp.status_code == 200
    assert resp.json() == {"help_requests": []}


def test_lists_help_requests_only_from_companies_that_invited_the_caller():
    invited_company = _create_company("Acme Inc")
    other_company = _create_company("Other Co")
    _invite_investor(invited_company, INVESTOR_X["email"])
    _seed_help_request(invited_company, gap="No churn alerting", tool="Stripe")
    _seed_help_request(other_company, gap="No email automation", tool="Mailchimp")

    _override(INVESTOR_X)
    resp = client.get("/engagement/help-requests")

    assert resp.status_code == 200
    body = resp.json()["help_requests"]
    assert len(body) == 1
    assert body[0]["company_id"] == invited_company
    assert body[0]["gap"] == "No churn alerting"


def test_two_investors_never_see_each_others_company_help_requests():
    company_a = _create_company("Company A")
    company_b = _create_company("Company B")
    _invite_investor(company_a, INVESTOR_X["email"])
    _invite_investor(company_b, INVESTOR_Y["email"])
    _seed_help_request(company_a, gap="Gap A", tool="Tool A")
    _seed_help_request(company_b, gap="Gap B", tool="Tool B")

    _override(INVESTOR_X)
    resp_x = client.get("/engagement/help-requests")
    _override(INVESTOR_Y)
    resp_y = client.get("/engagement/help-requests")

    gaps_x = {r["gap"] for r in resp_x.json()["help_requests"]}
    gaps_y = {r["gap"] for r in resp_y.json()["help_requests"]}
    assert gaps_x == {"Gap A"}
    assert gaps_y == {"Gap B"}


def test_revoked_investor_no_longer_sees_that_companys_help_requests():
    company_id = _create_company("Acme Inc")
    _invite_investor(company_id, INVESTOR_X["email"])
    _seed_help_request(company_id)

    _override(INVESTOR_X)
    resp_before = client.get("/engagement/help-requests")
    assert len(resp_before.json()["help_requests"]) == 1

    investors_store[company_id].clear()

    resp_after = client.get("/engagement/help-requests")
    assert resp_after.json() == {"help_requests": []}


def test_response_shows_company_request_and_date():
    company_id = _create_company("Acme Inc")
    _invite_investor(company_id, INVESTOR_X["email"])
    created = _seed_help_request(company_id, gap="No churn alerting", tool="Stripe")

    _override(INVESTOR_X)
    resp = client.get("/engagement/help-requests")

    entry = resp.json()["help_requests"][0]
    assert entry["company_id"] == company_id
    assert entry["company_name"] == "Acme Inc"
    assert entry["gap"] == "No churn alerting"
    assert entry["tool"] == "Stripe"
    assert entry["sent_at"] == created.sent_at.isoformat().replace("+00:00", "Z")
