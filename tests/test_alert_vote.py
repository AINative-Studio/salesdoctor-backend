"""SD-38: As a user, I want to vote Useful or Noise on an alert, so that
the rules improve.

Endpoint: PUT /companies/{id}/alerts/{alert_id}/vote

Acceptance criteria:
- A vote saves in one click and can be changed.
- Votes are stored through the platform feedback service.

"Code to reuse" on the SD-38 issue: "Reuse as is (platform) / Build new
(wiring)" -- core's real, working RLHF feedback service
(core/src/backend/app/api/v1/endpoints/rlhf.py:97,
POST /{project_id}/rlhf/feedback, confirmed by reading that file
directly). core's rlhf_feedback table has a real foreign key,
interaction_id REFERENCES rlhf_interactions(id) -- so posting feedback
for an alert first requires an interaction row to exist for it. This
module's connector (app/connectors/rlhf_feedback.py) therefore calls
core's two real, paired RLHF endpoints: POST .../rlhf/interactions once
per alert (logging the alert itself as the "interaction" being judged --
same idea as a human rating an AI suggestion), then POST
.../rlhf/feedback with that interaction_id and a thumbs_up/thumbs_down
feedback_type for Useful/Noise. Ensure this never hits one of the 3
other RLHF-shaped endpoints in this codebase (rlhf_dashboard.py,
rlhf_export.py) per the issue's own caution.

DoD:
- Starts with a failing test (this file's red commit).
- Read-only connectors: N/A for this story -- voting is an explicit
  write-through to the platform feedback service by design (the AC says
  "stored through the platform feedback service"); nothing here invents
  a parallel local source of truth for the vote's content.
- No AI arithmetic: the vote value is the literal string the caller
  chose ("useful"/"noise"); nothing here is computed or inferred.
- Row-level security test passes: a vote can only be read or cast
  through the company_id the alert actually belongs to.
"""
import httpx
import pytest
from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.connectors.rlhf_feedback import RlhfFeedbackError, submit_feedback
from app.main import app
from app.stores.alert_votes import alert_votes_store
from app.stores.alerts import alerts_store, publish_alert
from app.stores.companies import companies_store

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

INTERACTION_RESPONSE = {
    "interaction_id": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
    "session_id": "sess_123",
    "logged_at": "2026-12-18T00:00:00Z",
}

FEEDBACK_RESPONSE = {
    "feedback_id": "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
    "interaction_id": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
    "feedback_type": "thumbs_up",
    "created_at": "2026-12-18T00:00:01Z",
}


def _override_verified_user():
    return OWNER


def setup_function():
    companies_store.clear()
    alerts_store.clear()
    alert_votes_store.clear()
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    alerts_store.clear()
    alert_votes_store.clear()


def _create_company(name="Acme Inc"):
    resp = client.post("/companies", json={"name": name})
    assert resp.status_code == 201
    return resp.json()


def _mock_rlhf(respx_mock, interaction_payload=None, feedback_payload=None):
    respx_mock.post(
        "https://api.ainative.studio/api/v1/projects/proj-1/rlhf/interactions"
    ).mock(return_value=httpx.Response(201, json=interaction_payload or INTERACTION_RESPONSE))
    respx_mock.post(
        "https://api.ainative.studio/api/v1/projects/proj-1/rlhf/feedback"
    ).mock(return_value=httpx.Response(201, json=feedback_payload or FEEDBACK_RESPONSE))


def test_voting_useful_saves_in_one_click(respx_mock):
    _mock_rlhf(respx_mock)
    company = _create_company()
    alert = publish_alert(company["id"], "Deal gone dark", severity="warning")

    resp = client.put(
        f"/companies/{company['id']}/alerts/{alert.id}/vote",
        json={"vote": "useful"},
    )

    assert resp.status_code == 200
    assert resp.json()["vote"] == "useful"


def test_a_vote_can_be_changed(respx_mock):
    _mock_rlhf(respx_mock)
    company = _create_company()
    alert = publish_alert(company["id"], "Deal gone dark", severity="warning")

    client.put(f"/companies/{company['id']}/alerts/{alert.id}/vote", json={"vote": "useful"})
    resp = client.put(f"/companies/{company['id']}/alerts/{alert.id}/vote", json={"vote": "noise"})

    assert resp.status_code == 200
    assert resp.json()["vote"] == "noise"


def test_voting_noise_sends_thumbs_down_feedback_to_the_platform_service(respx_mock):
    """AC: 'Votes are stored through the platform feedback service.'"""
    _mock_rlhf(respx_mock)
    company = _create_company()
    alert = publish_alert(company["id"], "Deal gone dark", severity="warning")

    client.put(f"/companies/{company['id']}/alerts/{alert.id}/vote", json={"vote": "noise"})

    feedback_calls = [
        call for call in respx_mock.calls
        if call.request.url.path.endswith("/rlhf/feedback")
    ]
    assert len(feedback_calls) == 1
    import json as _json

    sent = _json.loads(feedback_calls[0].request.content)
    assert sent["feedback_type"] == "thumbs_down"


def test_voting_only_logs_one_interaction_even_when_the_vote_changes(respx_mock):
    """The same alert must reuse the same interaction_id across votes --
    only the feedback entry changes, not the underlying logged
    interaction."""
    _mock_rlhf(respx_mock)
    company = _create_company()
    alert = publish_alert(company["id"], "Deal gone dark", severity="warning")

    client.put(f"/companies/{company['id']}/alerts/{alert.id}/vote", json={"vote": "useful"})
    client.put(f"/companies/{company['id']}/alerts/{alert.id}/vote", json={"vote": "noise"})

    interaction_calls = [
        call for call in respx_mock.calls
        if call.request.url.path.endswith("/rlhf/interactions")
    ]
    assert len(interaction_calls) == 1


def test_vote_rejects_an_unknown_value(respx_mock):
    _mock_rlhf(respx_mock)
    company = _create_company()
    alert = publish_alert(company["id"], "Deal gone dark", severity="warning")

    resp = client.put(
        f"/companies/{company['id']}/alerts/{alert.id}/vote",
        json={"vote": "not-a-real-vote"},
    )

    assert resp.status_code == 422


def test_vote_404s_for_unknown_alert(respx_mock):
    _mock_rlhf(respx_mock)
    company = _create_company()

    resp = client.put(
        f"/companies/{company['id']}/alerts/does-not-exist/vote",
        json={"vote": "useful"},
    )

    assert resp.status_code == 404


def test_vote_404s_for_unknown_company(respx_mock):
    _mock_rlhf(respx_mock)

    resp = client.put(
        "/companies/does-not-exist/alerts/does-not-exist/vote",
        json={"vote": "useful"},
    )

    assert resp.status_code == 404


def test_vote_requires_authentication(respx_mock):
    _mock_rlhf(respx_mock)
    company = _create_company()
    alert = publish_alert(company["id"], "Deal gone dark", severity="warning")
    app.dependency_overrides.pop(require_ainative_user, None)

    resp = client.put(
        f"/companies/{company['id']}/alerts/{alert.id}/vote",
        json={"vote": "useful"},
    )

    assert resp.status_code == 401


def test_vote_returns_503_when_the_platform_feedback_service_is_unreachable(respx_mock):
    respx_mock.post(
        "https://api.ainative.studio/api/v1/projects/proj-1/rlhf/interactions"
    ).mock(side_effect=httpx.ConnectError("connection refused"))
    company = _create_company()
    alert = publish_alert(company["id"], "Deal gone dark", severity="warning")

    resp = client.put(
        f"/companies/{company['id']}/alerts/{alert.id}/vote",
        json={"vote": "useful"},
    )

    assert resp.status_code == 503


def test_voting_is_scoped_to_its_own_company_row_level_security(respx_mock):
    """A vote can only be cast on an alert through the company_id it
    actually belongs to, even though both companies share the same
    process-wide alert and vote stores."""
    _mock_rlhf(respx_mock)
    company_a = _create_company("Acme Inc")
    company_b = _create_company("Beta Co")
    alert = publish_alert(company_a["id"], "Acme-only alert", severity="warning")

    resp = client.put(
        f"/companies/{company_b['id']}/alerts/{alert.id}/vote",
        json={"vote": "useful"},
    )

    assert resp.status_code == 404
    assert alert_votes_store.get(company_a["id"], {}).get(alert.id) is None


def test_log_interaction_calls_the_real_rlhf_endpoint(respx_mock):
    """Unit-level check on the connector client itself: it must call
    core's real, documented RLHF endpoints (the 'Code to reuse' endpoint
    named on the issue), not an invented path, and never one of the
    other 3 RLHF-shaped endpoints (dashboard/export)."""
    from app.connectors import rlhf_feedback as rlhf_module

    route = respx_mock.post(
        "https://api.ainative.studio/api/v1/projects/proj-1/rlhf/interactions"
    ).mock(return_value=httpx.Response(201, json=INTERACTION_RESPONSE))

    import asyncio

    result = asyncio.run(
        rlhf_module.log_interaction(
            project_id="proj-1",
            prompt="Alert raised",
            response="Deal gone dark",
            agent_id="alert-engine",
            session_id="company-1",
        )
    )

    assert route.called
    assert result["interaction_id"] == INTERACTION_RESPONSE["interaction_id"]


def test_submit_feedback_includes_an_optional_comment_in_the_payload(respx_mock):
    """submit_feedback()'s comment parameter is optional and no caller
    in this repo passes one today -- directly exercise the branch that
    adds it to the outgoing payload when it is supplied."""
    route = respx_mock.post(
        "https://api.ainative.studio/api/v1/projects/proj-1/rlhf/feedback"
    ).mock(return_value=httpx.Response(201, json=FEEDBACK_RESPONSE))

    import asyncio

    asyncio.run(
        submit_feedback(
            project_id="proj-1",
            interaction_id="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
            feedback_type="thumbs_up",
            comment="confirmed with the customer",
        )
    )

    import json as _json

    sent_body = _json.loads(route.calls.last.request.content)
    assert sent_body["comment"] == "confirmed with the customer"


def test_submit_feedback_raises_typed_error_on_failure(respx_mock):
    respx_mock.post(
        "https://api.ainative.studio/api/v1/projects/proj-1/rlhf/feedback"
    ).mock(return_value=httpx.Response(503))

    from app.connectors import rlhf_feedback as rlhf_module
    import asyncio

    with pytest.raises(RlhfFeedbackError):
        asyncio.run(
            rlhf_module.submit_feedback(
                project_id="proj-1",
                interaction_id="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
                feedback_type="thumbs_up",
            )
        )
