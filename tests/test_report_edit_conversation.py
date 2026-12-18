"""SD-74: As a founder, I want to edit the report by asking, so that
changes are quick.

SD-73 (#80, merged) built single-turn drafting: one prompt in, one
commentary out, with every number locked behind a placeholder token. This
story's own scope, per the issue's "Code to reuse" note ("Conversational
edit layer compounds SD-73's number-locking structural risk across
multiple turns"), is the conversational, multi-turn layer on top of that:
asking to "compare with last month", "add a new hire" or "shorten sales"
must revise the *existing* draft in place across turns, not restart from
the bare report figures each time the way SD-73's single-shot endpoint
does.

Acceptance criteria under test:
- Asking to compare with last month, add a new hire or shorten sales
  changes the wording and keeps every number -- across multiple
  conversational turns on the same report, each turn building on the
  previous commentary rather than overwriting it from scratch.

Plus the definition-of-done's row-level security test: one company's
edit conversation (prior turns included) must never be reachable,
extendable, or visible through another company's id.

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
    record_reading(company_id, "mrr", date(2026, 11, 14), mrr_value - 1_000.0)
    record_reading(company_id, "mrr", date(2026, 12, 14), mrr_value)
    resp = client.post(
        f"/companies/{company_id}/reports",
        json={"period": "2026-12", "kpis": {"mrr": "Monthly Recurring Revenue"}},
    )
    return resp.json()


def _post_edit(company_id: str, report_id: str, prompt: str) -> dict:
    resp = client.post(
        f"/companies/{company_id}/reports/{report_id}/edits",
        json={"prompt": prompt},
    )
    return resp


@pytest.fixture
def capture_prompts(monkeypatch):
    """Stub chat_completions.complete to both record the prompt it was
    sent (so the test can assert conversation history was carried
    forward) and reply with prose that uses whatever locked placeholder
    tokens the prompt offered.
    """
    sent_prompts: list[str] = []

    async def _fake_complete(prompt: str) -> str:
        sent_prompts.append(prompt)
        return (
            "Revenue grew steadily this month, led by {{figure:mrr}} in "
            "Monthly Recurring Revenue, up from {{figure:mrr:previous}} "
            "last month. The team is focused on sustaining this momentum."
        )

    monkeypatch.setattr(chat_completions_module, "complete", _fake_complete)
    return sent_prompts


def test_second_edit_turn_carries_forward_the_prior_commentary_as_context(
    capture_prompts,
):
    """AC: a second conversational turn on the same report ("shorten
    sales") must build on the *previous* draft's commentary, not just
    the bare report figures all over again -- the hallmark of a
    conversational edit rather than a repeated single-shot draft.
    """
    company_id = _create_company()
    report = _create_report(company_id)

    first = _post_edit(company_id, report["id"], "Make it punchier").json()
    _post_edit(company_id, report["id"], "Now shorten it")

    assert len(capture_prompts) == 2
    first_prompt, second_prompt = capture_prompts
    # The first turn had nothing to build on yet.
    assert first["commentary"] not in first_prompt
    # The second turn's prompt must include the previous turn's rendered
    # commentary as conversation history -- proof this is a revision of
    # the existing draft, not a fresh one.
    assert first["commentary"] in second_prompt
    assert "Now shorten it" in second_prompt


def test_edit_turn_can_reference_a_locked_previous_period_figure(capture_prompts):
    """AC: 'Asking to compare with last month ... changes the wording and
    keeps every number.' The previous period's value is made available to
    the model only as its own locked placeholder token
    (never a raw number) and is resolved back verbatim afterward, exactly
    like the current period's figure.
    """
    company_id = _create_company()
    report = _create_report(company_id, mrr_value=12_000.0)

    resp = _post_edit(company_id, report["id"], "Compare this month with last month")

    assert resp.status_code == 201
    commentary = resp.json()["commentary"]
    cleaned = commentary.replace(",", "").replace(".0", "")
    assert "12000" in cleaned  # this month's locked figure
    assert "11000" in cleaned  # last month's locked figure
    assert "{{figure:" not in commentary

    prompt_sent = capture_prompts[0]
    assert "{{figure:mrr:previous}}" in prompt_sent
    # The model is never shown the raw previous-period number either.
    assert "11000" not in prompt_sent
    assert "11,000" not in prompt_sent


def test_edit_conversation_rejects_a_later_turn_that_tampers_with_a_locked_number(
    monkeypatch,
):
    """Structural enforcement holds on every turn, not just the first:
    a later conversational turn that drops a locked placeholder and
    free-types its own number must be rejected, and the earlier
    (good) turn must remain the latest valid commentary -- not silently
    replaced by the bad one.
    """
    company_id = _create_company()
    report = _create_report(company_id, mrr_value=12_000.0)

    async def _good_complete(prompt: str) -> str:
        return "Revenue reached {{figure:mrr}} this month."

    async def _tampering_complete(prompt: str) -> str:
        return "Revenue reached $99,999 this month, way up."

    monkeypatch.setattr(chat_completions_module, "complete", _good_complete)
    good = _post_edit(company_id, report["id"], "Make it punchier").json()

    monkeypatch.setattr(chat_completions_module, "complete", _tampering_complete)
    bad_resp = _post_edit(company_id, report["id"], "Now add a wild number")

    assert bad_resp.status_code == 422
    assert "99999" not in bad_resp.text.replace(",", "")

    listed = client.get(f"/companies/{company_id}/reports/{report['id']}/edits").json()
    edits = listed["edits"]
    assert len(edits) == 1
    assert edits[0]["id"] == good["id"]


def test_report_edit_conversation_is_isolated_per_company_row_level_security(
    capture_prompts,
):
    """DoD: Row-level security test passes -- extended to the
    conversational thread itself. Company A's prior edit turns must
    never be reachable or extendable through Company B's id, even when a
    report id is guessed/shared across the request.
    """
    company_a = _create_company("Company A")
    company_b = _create_company("Company B")
    report_a = _create_report(company_a, mrr_value=12_000.0)

    _post_edit(company_a, report_a["id"], "Make it punchier")

    # Company B can't extend company A's conversation by guessing the
    # report id under its own company id.
    resp_wrong_company = _post_edit(company_b, report_a["id"], "Now shorten it")
    assert resp_wrong_company.status_code == 404

    # No cross-company prompt ever reached the model with company A's
    # prior commentary leaking into a company-B-scoped call.
    assert len(capture_prompts) == 1
