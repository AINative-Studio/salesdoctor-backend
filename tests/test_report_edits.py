"""SD-73: As a founder, I want the AI to draft the commentary, so that I
only review it.

Acceptance criteria under test:
- Commentary drafts from the saved numbers.
- A prompt can change wording, order and emphasis, never a number.

Plus the definition-of-done's row-level security test: one company's
report commentary must never be draftable, nor visible, through another
company's id.

Endpoint:
- POST /companies/{id}/reports/{report_id}/edits
"""
import uuid
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.connectors import chat_completions as chat_completions_module
from app.main import app
from app.stores.companies import companies_store
from app.stores.kpi_history import kpi_history_store, record_reading
from app.stores.report_edits import report_edits_store
from app.stores.reports import reports_store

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
    kpi_history_store.clear()
    reports_store.clear()
    report_edits_store.clear()
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    kpi_history_store.clear()
    reports_store.clear()
    report_edits_store.clear()


def _create_company(name: str = "Acme Inc") -> str:
    resp = client.post("/companies", json={"name": name})
    return resp.json()["id"]


def _create_report(company_id: str, mrr_value: float = 12_000.0) -> dict:
    record_reading(company_id, "mrr", date(2026, 12, 14), mrr_value)
    resp = client.post(
        f"/companies/{company_id}/reports",
        json={"period": "2026-12", "kpis": {"mrr": "Monthly Recurring Revenue"}},
    )
    return resp.json()


@pytest.fixture(autouse=True)
def _stub_chat_completions(monkeypatch):
    """Stub the core chat/completions call so tests never make a real
    network request. Returns prose that references the figure's locked
    placeholder token rather than retyping a number — the shape a
    well-behaved model reply takes under this story's prompt contract.
    """

    async def _fake_complete(prompt: str) -> str:
        return (
            "Revenue grew steadily this month, led by {{figure:mrr}} in "
            "Monthly Recurring Revenue. The team is focused on sustaining "
            "this momentum into next quarter."
        )

    monkeypatch.setattr(chat_completions_module, "complete", _fake_complete)
    return _fake_complete


# --- POST /companies/{id}/reports/{report_id}/edits ------------------------


def test_post_edits_requires_authentication():
    company_id = _create_company()
    report = _create_report(company_id)
    app.dependency_overrides.pop(require_ainative_user, None)

    resp = client.post(
        f"/companies/{company_id}/reports/{report['id']}/edits",
        json={"prompt": "Make it punchier"},
    )
    assert resp.status_code == 401


def test_post_edits_unknown_company_returns_404():
    resp = client.post(
        f"/companies/{uuid.uuid4()}/reports/{uuid.uuid4()}/edits",
        json={"prompt": "Make it punchier"},
    )
    assert resp.status_code == 404


def test_post_edits_unknown_report_returns_404():
    company_id = _create_company()
    resp = client.post(
        f"/companies/{company_id}/reports/{uuid.uuid4()}/edits",
        json={"prompt": "Make it punchier"},
    )
    assert resp.status_code == 404


def test_post_edits_drafts_commentary_from_saved_numbers():
    """AC: 'Commentary drafts from the saved numbers.'"""
    company_id = _create_company()
    report = _create_report(company_id, mrr_value=12_000.0)

    resp = client.post(
        f"/companies/{company_id}/reports/{report['id']}/edits",
        json={"prompt": "Make it punchier"},
    )

    assert resp.status_code == 201
    body = resp.json()
    assert body["report_id"] == report["id"]
    # The saved figure's actual value appears in the rendered commentary —
    # drafted from the real saved number, not an arbitrary string.
    assert "12000" in body["commentary"].replace(",", "").replace(".0", "")
    assert "{{figure:" not in body["commentary"]


def test_post_edits_prompt_changes_wording_never_a_number():
    """AC: 'A prompt can change wording, order and emphasis, never a
    number.' Structural enforcement: even if the stubbed model reply
    tried to retype a digit next to the locked placeholder, the figure
    value actually rendered must still equal the stored reading exactly.
    """
    company_id = _create_company()
    report = _create_report(company_id, mrr_value=45_678.0)

    resp = client.post(
        f"/companies/{company_id}/reports/{report['id']}/edits",
        json={"prompt": "Make it punchier and more urgent"},
    )

    assert resp.status_code == 201
    commentary = resp.json()["commentary"]
    assert "45678" in commentary.replace(",", "").replace(".0", "")


def test_post_edits_returns_502_when_drafting_service_is_unavailable(monkeypatch):
    """The router's ChatCompletionsError -> 502 branch: a failed/unreach-
    able chat-completions call must surface as a retryable 502, not a
    500 or a silently-empty draft."""
    company_id = _create_company()
    report = _create_report(company_id)

    async def _failing_complete(prompt: str) -> str:
        raise chat_completions_module.ChatCompletionsError("connection reset")

    monkeypatch.setattr(chat_completions_module, "complete", _failing_complete)

    resp = client.post(
        f"/companies/{company_id}/reports/{report['id']}/edits",
        json={"prompt": "Make it punchier"},
    )

    assert resp.status_code == 502
    assert "unavailable" in resp.json()["detail"].lower()


def test_post_edits_rejects_model_reply_that_tampers_with_a_locked_number(monkeypatch):
    """Structural enforcement, not prompt discipline alone: a model reply
    that drops a figure's locked placeholder and invents its own number
    in its place must be rejected rather than saved/served as-is.
    """
    company_id = _create_company()
    report = _create_report(company_id, mrr_value=12_000.0)

    async def _tampering_complete(prompt: str) -> str:
        # No {{figure:mrr}} token at all -- the model tried to free-type
        # its own number instead of using the locked placeholder.
        return "Revenue grew to $99,999 this month, a huge leap."

    monkeypatch.setattr(chat_completions_module, "complete", _tampering_complete)

    resp = client.post(
        f"/companies/{company_id}/reports/{report['id']}/edits",
        json={"prompt": "Make it punchier"},
    )

    assert resp.status_code == 422
    assert "99999" not in resp.text.replace(",", "")


def test_post_edits_stores_and_lists_prior_drafts():
    company_id = _create_company()
    report = _create_report(company_id)

    first = client.post(
        f"/companies/{company_id}/reports/{report['id']}/edits",
        json={"prompt": "Make it punchier"},
    ).json()

    resp = client.get(f"/companies/{company_id}/reports/{report['id']}/edits")
    assert resp.status_code == 200
    edits = resp.json()["edits"]
    assert len(edits) == 1
    assert edits[0]["id"] == first["id"]


# --- DoD: row-level security test ------------------------------------------


def test_report_edits_are_isolated_per_company_row_level_security():
    """DoD: Row-level security test passes.

    Company A's report commentary must never be draftable, nor visible,
    through Company B's id -- even when both share the same process-wide
    store.
    """
    company_a = _create_company("Company A")
    company_b = _create_company("Company B")
    report_a = _create_report(company_a, mrr_value=12_000.0)

    edit_a = client.post(
        f"/companies/{company_a}/reports/{report_a['id']}/edits",
        json={"prompt": "Make it punchier"},
    ).json()

    # Company A's report id is unreachable through company B's id.
    resp_wrong_company = client.post(
        f"/companies/{company_b}/reports/{report_a['id']}/edits",
        json={"prompt": "Make it punchier"},
    )
    assert resp_wrong_company.status_code == 404

    # Company B's own edits list never includes company A's draft.
    resp_list_wrong_company = client.get(
        f"/companies/{company_b}/reports/{report_a['id']}/edits"
    )
    assert resp_list_wrong_company.status_code == 404
    assert edit_a["report_id"] == report_a["id"]
