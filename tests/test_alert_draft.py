"""SD-48: As a salesperson, I want a draft follow-up after a call, so
that I reply fast.

Acceptance criteria under test:
- A draft is written and shown for review.
- No code path can send it.

Plus the definition-of-done's row-level security test: an alert's draft
must only ever be reachable through the company_id it actually belongs
to.

Endpoint: POST /companies/{id}/alerts/{alert_id}/draft

"Code to reuse" on the SD-48 issue: "Build new. None found." This
follows the same shape as app/stores/report_edits.py (SD-73/SD-74): the
model is called through app/connectors/chat_completions.py purely for
prose, and this module never exposes a way to actually deliver the
drafted text anywhere -- it is written and stored for review only.
"""
import uuid

import pytest
from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.connectors import chat_completions as chat_completions_module
from app.main import app
from app.stores.alert_drafts import alert_drafts_store
from app.stores.alerts import alerts_store, publish_alert
from app.stores.companies import companies_store

client = TestClient(app)

VERIFIED_USER = {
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
    return VERIFIED_USER


def setup_function():
    companies_store.clear()
    alerts_store.clear()
    alert_drafts_store.clear()
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    alerts_store.clear()
    alert_drafts_store.clear()


def _create_company(name: str = "Acme Inc") -> str:
    resp = client.post("/companies", json={"name": name})
    return resp.json()["id"]


@pytest.fixture(autouse=True)
def _stub_chat_completions(monkeypatch):
    """Stub the core chat/completions call so tests never make a real
    network request."""

    async def _fake_complete(prompt: str) -> str:
        return (
            "Hi there -- following up on our call. Happy to answer any "
            "remaining questions whenever works for you."
        )

    monkeypatch.setattr(chat_completions_module, "complete", _fake_complete)
    return _fake_complete


# --- POST /companies/{id}/alerts/{alert_id}/draft --------------------------


def test_post_draft_requires_authentication():
    company_id = _create_company()
    alert = publish_alert(company_id, "Buyer went quiet after the demo")
    app.dependency_overrides.pop(require_ainative_user, None)

    resp = client.post(f"/companies/{company_id}/alerts/{alert.id}/draft")
    assert resp.status_code == 401


def test_post_draft_unknown_company_returns_404():
    resp = client.post(f"/companies/{uuid.uuid4()}/alerts/{uuid.uuid4()}/draft")
    assert resp.status_code == 404


def test_post_draft_unknown_alert_returns_404():
    company_id = _create_company()
    resp = client.post(f"/companies/{company_id}/alerts/{uuid.uuid4()}/draft")
    assert resp.status_code == 404


def test_post_draft_writes_a_draft_for_review():
    """AC: 'A draft is written and shown for review.'"""
    company_id = _create_company()
    alert = publish_alert(company_id, "Buyer went quiet after the demo")

    resp = client.post(f"/companies/{company_id}/alerts/{alert.id}/draft")

    assert resp.status_code == 201
    body = resp.json()
    assert body["alert_id"] == alert.id
    assert body["company_id"] == company_id
    assert body["status"] == "draft"
    assert "following up" in body["text"].lower()


def test_post_draft_response_has_no_send_field_or_action():
    """AC: 'No code path can send it.' The response shape itself carries
    no sent/sent_at/delivered field and no action that would deliver the
    draft anywhere -- it is reviewable text only.
    """
    company_id = _create_company()
    alert = publish_alert(company_id, "Buyer went quiet after the demo")

    resp = client.post(f"/companies/{company_id}/alerts/{alert.id}/draft")

    body = resp.json()
    assert "sent" not in body
    assert "sent_at" not in body
    assert "delivered" not in body
    assert set(body.keys()) == {"id", "alert_id", "company_id", "text", "status", "created_at"}


def test_alert_draft_router_exposes_no_send_endpoint():
    """AC: 'No code path can send it.' Structural check on the router
    itself: there is no route anywhere under this alert's draft path that
    could deliver it (e.g. a PATCH/PUT to mark it sent, or a /send path).
    """
    from app.routers.alert_drafts import router as alert_drafts_router

    for route in alert_drafts_router.routes:
        assert "send" not in route.path.lower()
        assert route.methods <= {"POST", "GET"}


def test_post_draft_stores_and_can_be_listed():
    company_id = _create_company()
    alert = publish_alert(company_id, "Buyer went quiet after the demo")

    created = client.post(f"/companies/{company_id}/alerts/{alert.id}/draft").json()

    resp = client.get(f"/companies/{company_id}/alerts/{alert.id}/draft")
    assert resp.status_code == 200
    drafts = resp.json()["drafts"]
    assert len(drafts) == 1
    assert drafts[0]["id"] == created["id"]


# --- DoD: row-level security test ------------------------------------------


def test_post_draft_returns_502_when_drafting_service_is_unavailable(monkeypatch):
    """The router's ChatCompletionsError -> 502 branch: a failed/unreach-
    able chat-completions call must surface as a retryable 502, not a
    500 or a silently-empty draft."""
    company_id = _create_company()
    alert = publish_alert(company_id, "Buyer went quiet after the demo")

    async def _failing_complete(prompt: str) -> str:
        raise chat_completions_module.ChatCompletionsError("connection reset")

    monkeypatch.setattr(chat_completions_module, "complete", _failing_complete)

    resp = client.post(f"/companies/{company_id}/alerts/{alert.id}/draft")

    assert resp.status_code == 502
    assert "unavailable" in resp.json()["detail"].lower()


def test_alert_draft_is_isolated_per_company_row_level_security():
    """DoD: Row-level security test passes.

    Company A's alert draft must never be draftable, nor visible, through
    Company B's id -- even when both share the same process-wide store.
    """
    company_a = _create_company("Company A")
    company_b = _create_company("Company B")
    alert_a = publish_alert(company_a, "Buyer went quiet after the demo")

    draft_a = client.post(
        f"/companies/{company_a}/alerts/{alert_a.id}/draft"
    ).json()

    # Company A's alert id is unreachable through company B's id.
    resp_wrong_company = client.post(
        f"/companies/{company_b}/alerts/{alert_a.id}/draft"
    )
    assert resp_wrong_company.status_code == 404

    # Company B's own draft list never includes company A's draft.
    resp_list_wrong_company = client.get(
        f"/companies/{company_b}/alerts/{alert_a.id}/draft"
    )
    assert resp_list_wrong_company.status_code == 404
    assert draft_a["company_id"] == company_a
