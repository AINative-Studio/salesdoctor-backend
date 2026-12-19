"""SD-52: As a founder, I want to ask AINative for help with a gap, so
that I can get a connector or agent built.

Acceptance criteria under test:
- A request form names the gap and the tool.
- The request arrives with the company, requester and gap.
- The founder sees that it was sent.

Plus the definition-of-done's row-level security test: one company's help
requests must never be visible through another company's id.

Endpoints:
- POST /companies/{id}/help-requests
- GET  /companies/{id}/help-requests

Narrowed scope note (see app/stores/help_requests.py's module docstring
and this story's PR body): the issue's "Code to reuse" entry says "NEEDS
FROM PAUL/USER: a decision on which internal channel (Slack/email)
receives these requests." That decision blocks only the internal
notification-delivery side (AINative actually being paged in Slack or
email) — not any of the three AC bullets above, which are all about the
founder-facing request/list surface. Per .ainative/rules/story-sizing.md
(same precedent as SD-80a/82a/62a), this test module covers the
independently-buildable founder-facing half only; no test here asserts
anything about Slack or email delivery.
"""
from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.main import app
from app.stores.companies import companies_store
from app.stores.help_requests import help_requests_store

client = TestClient(app)

VERIFIED_USER = {
    "status": "READY",
    "email": "requester@example.com",
    "user_id": "22222222-2222-2222-2222-222222222222",
    "project_id": "proj-1",
    "organization_id": "org-1",
    "auth_method": "api_key",
    "tier": "pro",
    "role": "user",
}

NON_MEMBER_USER = {
    "status": "READY",
    "email": "outsider@example.com",
    "user_id": "99999999-9999-9999-9999-999999999999",
    "project_id": "proj-1",
    "organization_id": "org-1",
    "auth_method": "api_key",
    "tier": "pro",
    "role": "user",
}

_current_user = VERIFIED_USER


def _override_verified_user():
    return _current_user


def setup_function():
    global _current_user
    _current_user = VERIFIED_USER
    companies_store.clear()
    help_requests_store.clear()
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    help_requests_store.clear()


def _create_company(name: str = "Acme Inc") -> str:
    resp = client.post("/companies", json={"name": name})
    return resp.json()["id"]


# --- POST /companies/{id}/help-requests ------------------------------------


def test_post_help_request_requires_authentication():
    company_id = _create_company()
    app.dependency_overrides.pop(require_ainative_user, None)

    resp = client.post(
        f"/companies/{company_id}/help-requests",
        json={"gap": "No churn alerting", "tool": "Stripe"},
    )

    assert resp.status_code in (401, 403)


def test_post_help_request_404s_for_unknown_company():
    resp = client.post(
        "/companies/does-not-exist/help-requests",
        json={"gap": "No churn alerting", "tool": "Stripe"},
    )

    assert resp.status_code == 404


def test_post_help_request_rejects_a_non_member_with_403():
    """_require_company_member fails closed: an otherwise-authenticated
    AINative user who simply isn't on this company's roster must be
    rejected, same pattern as SD-05's members.py and SD-80a's
    investors.py."""
    global _current_user
    company_id = _create_company()
    _current_user = NON_MEMBER_USER

    resp = client.post(
        f"/companies/{company_id}/help-requests",
        json={"gap": "No churn alerting", "tool": "Stripe"},
    )

    assert resp.status_code == 403


def test_post_help_request_rejects_missing_gap():
    """AC: 'A request form names the gap and the tool.' Both fields are
    required — a request naming only a tool is not a complete request."""
    company_id = _create_company()

    resp = client.post(
        f"/companies/{company_id}/help-requests",
        json={"gap": "", "tool": "Stripe"},
    )

    assert resp.status_code == 422


def test_post_help_request_rejects_missing_tool():
    company_id = _create_company()

    resp = client.post(
        f"/companies/{company_id}/help-requests",
        json={"gap": "No churn alerting", "tool": ""},
    )

    assert resp.status_code == 422


def test_post_help_request_names_the_gap_and_tool():
    """AC: 'A request form names the gap and the tool.'"""
    company_id = _create_company()

    resp = client.post(
        f"/companies/{company_id}/help-requests",
        json={"gap": "No churn alerting", "tool": "Stripe"},
    )

    assert resp.status_code == 201
    body = resp.json()
    assert body["gap"] == "No churn alerting"
    assert body["tool"] == "Stripe"


def test_post_help_request_arrives_with_company_requester_and_gap():
    """AC: 'The request arrives with the company, requester and gap.'"""
    company_id = _create_company()

    resp = client.post(
        f"/companies/{company_id}/help-requests",
        json={"gap": "No churn alerting", "tool": "Stripe"},
    )

    assert resp.status_code == 201
    body = resp.json()
    assert body["company_id"] == company_id
    assert body["requester_email"] == VERIFIED_USER["email"]
    assert body["requester_user_id"] == VERIFIED_USER["user_id"]
    assert body["gap"] == "No churn alerting"


def test_post_help_request_response_confirms_it_was_sent():
    """AC: 'The founder sees that it was sent.' The create response itself
    is the confirmation the founder sees immediately after submitting the
    form - it must carry an id, a sent timestamp, and an explicit status."""
    company_id = _create_company()

    resp = client.post(
        f"/companies/{company_id}/help-requests",
        json={"gap": "No churn alerting", "tool": "Stripe"},
    )

    assert resp.status_code == 201
    body = resp.json()
    assert body["id"]
    assert body["sent_at"]
    assert body["status"] == "sent"


# --- GET /companies/{id}/help-requests --------------------------------------


def test_get_help_requests_requires_authentication():
    company_id = _create_company()
    app.dependency_overrides.pop(require_ainative_user, None)

    resp = client.get(f"/companies/{company_id}/help-requests")

    assert resp.status_code in (401, 403)


def test_get_help_requests_rejects_a_non_member_with_403():
    global _current_user
    company_id = _create_company()
    _current_user = NON_MEMBER_USER

    resp = client.get(f"/companies/{company_id}/help-requests")

    assert resp.status_code == 403


def test_get_help_requests_404s_for_unknown_company():
    resp = client.get("/companies/does-not-exist/help-requests")

    assert resp.status_code == 404


def test_get_help_requests_lets_the_founder_see_it_was_sent():
    """AC: 'The founder sees that it was sent.' A later GET must show the
    same request the founder just submitted, with its sent confirmation
    still intact - not just the create response."""
    company_id = _create_company()
    client.post(
        f"/companies/{company_id}/help-requests",
        json={"gap": "No churn alerting", "tool": "Stripe"},
    )

    resp = client.get(f"/companies/{company_id}/help-requests")

    assert resp.status_code == 200
    requests = resp.json()["help_requests"]
    assert len(requests) == 1
    assert requests[0]["gap"] == "No churn alerting"
    assert requests[0]["tool"] == "Stripe"
    assert requests[0]["status"] == "sent"


def test_get_help_requests_lists_every_request_for_the_company():
    company_id = _create_company()
    client.post(
        f"/companies/{company_id}/help-requests",
        json={"gap": "No churn alerting", "tool": "Stripe"},
    )
    client.post(
        f"/companies/{company_id}/help-requests",
        json={"gap": "No call transcripts", "tool": "Fireflies"},
    )

    resp = client.get(f"/companies/{company_id}/help-requests")

    assert resp.status_code == 200
    requests = resp.json()["help_requests"]
    assert len(requests) == 2
    gaps = {r["gap"] for r in requests}
    assert gaps == {"No churn alerting", "No call transcripts"}


def test_help_requests_are_scoped_to_their_own_company_row_level_security():
    """DoD: 'Row-level security test passes.' Company B's help request
    must never be visible through company A's id, and vice versa - even
    though both companies' requests live in the same process-wide
    store."""
    company_a = _create_company("Company A")
    company_b = _create_company("Company B")

    client.post(
        f"/companies/{company_b}/help-requests",
        json={"gap": "No churn alerting", "tool": "Stripe"},
    )

    resp_a = client.get(f"/companies/{company_a}/help-requests")
    resp_b = client.get(f"/companies/{company_b}/help-requests")

    assert resp_a.status_code == 200
    assert resp_b.status_code == 200
    assert resp_a.json()["help_requests"] == []
    assert len(resp_b.json()["help_requests"]) == 1


def test_post_help_request_for_one_company_is_never_readable_via_another():
    """DoD row-level security, the create-time half: a request id created
    under company A must not surface in company B's list even if company
    B happens to be queried right after."""
    company_a = _create_company("Company A")
    company_b = _create_company("Company B")

    resp = client.post(
        f"/companies/{company_a}/help-requests",
        json={"gap": "No churn alerting", "tool": "Stripe"},
    )
    request_id = resp.json()["id"]

    resp_b = client.get(f"/companies/{company_b}/help-requests")

    ids_in_b = {r["id"] for r in resp_b.json()["help_requests"]}
    assert request_id not in ids_in_b
