"""SD-79 (#86): As a founder, I want an investor update skill, so that I
can ask for the update in plain words.

Acceptance criteria under test:
- Asking for a monthly update checks that every source is fresh, lists
  gaps, then drafts the report.

Plus the definition-of-done's row-level security test: one company's
investor update must never be requestable, nor visible, through another
company's id.

Endpoint:
- POST /companies/{id}/reports/{report_id}/investor-update
"""
import uuid
from datetime import date, datetime, timedelta, timezone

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


def _create_report(company_id: str, kpis: dict) -> dict:
    resp = client.post(
        f"/companies/{company_id}/reports",
        json={"period": "2026-12", "kpis": kpis},
    )
    return resp.json()


@pytest.fixture(autouse=True)
def _stub_chat_completions(monkeypatch):
    """Same stub shape as tests/test_report_edits.py — returns prose
    that references the figure's locked placeholder token rather than
    retyping a number."""

    async def _fake_complete(prompt: str) -> str:
        return (
            "Revenue grew steadily this month, led by {{figure:mrr}} in "
            "Monthly Recurring Revenue. The team is focused on sustaining "
            "this momentum into next quarter."
        )

    monkeypatch.setattr(chat_completions_module, "complete", _fake_complete)
    return _fake_complete


# --- POST /companies/{id}/reports/{report_id}/investor-update --------------


def test_post_investor_update_requires_authentication():
    company_id = _create_company()
    record_reading(company_id, "mrr", date(2026, 12, 1), 12_000.0)
    report = _create_report(company_id, {"mrr": "Monthly Recurring Revenue"})
    app.dependency_overrides.pop(require_ainative_user, None)

    resp = client.post(
        f"/companies/{company_id}/reports/{report['id']}/investor-update"
    )
    assert resp.status_code == 401


def test_post_investor_update_unknown_company_returns_404():
    resp = client.post(
        f"/companies/{uuid.uuid4()}/reports/{uuid.uuid4()}/investor-update"
    )
    assert resp.status_code == 404


def test_post_investor_update_unknown_report_returns_404():
    company_id = _create_company()
    resp = client.post(
        f"/companies/{company_id}/reports/{uuid.uuid4()}/investor-update"
    )
    assert resp.status_code == 404


def test_post_investor_update_drafts_when_every_source_is_fresh():
    """AC: 'Asking for a monthly update checks that every source is
    fresh ... then drafts the report.' A figure just pulled (pulled_at
    now) is fresh — the draft proceeds and the response carries no gaps.
    """
    company_id = _create_company()
    record_reading(company_id, "mrr", date(2026, 12, 1), 12_000.0)
    report = _create_report(company_id, {"mrr": "Monthly Recurring Revenue"})

    resp = client.post(
        f"/companies/{company_id}/reports/{report['id']}/investor-update"
    )

    assert resp.status_code == 201
    body = resp.json()
    assert body["gaps"] == []
    assert body["stale_sources"] == []
    assert body["drafted"] is True
    assert body["commentary"] is not None
    assert "{{figure:" not in body["commentary"]


def test_post_investor_update_lists_gap_for_missing_figure_and_still_drafts():
    """AC: '... lists gaps, then drafts the report.' A KPI named on the
    report with no saved reading yet (figure.value is None, the existing
    SD-72 'missing' convention) is a gap — listed, but the update still
    drafts from whatever real figures it does have.
    """
    company_id = _create_company()
    record_reading(company_id, "mrr", date(2026, 12, 1), 12_000.0)
    report = _create_report(
        company_id,
        {"mrr": "Monthly Recurring Revenue", "nrr": "Net Revenue Retention"},
    )

    resp = client.post(
        f"/companies/{company_id}/reports/{report['id']}/investor-update"
    )

    assert resp.status_code == 201
    body = resp.json()
    assert body["gaps"] == ["nrr"]
    assert body["drafted"] is True
    assert body["commentary"] is not None


def test_post_investor_update_flags_stale_source_but_still_drafts():
    """A figure whose pulled_at is older than the staleness threshold is
    reported as stale (AC: 'checks that every source is fresh') — the
    update still drafts from the real, if stale, figure rather than
    blocking the founder from ever seeing a report.
    """
    company_id = _create_company()
    record_reading(company_id, "mrr", date(2026, 12, 1), 12_000.0)
    report = _create_report(company_id, {"mrr": "Monthly Recurring Revenue"})

    # Backdate the saved figure's pulled_at well past the staleness
    # threshold, simulating a source that hasn't synced recently.
    stale_report = reports_store[company_id][0]
    stale_report.figures[0].pulled_at = datetime.now(timezone.utc) - timedelta(days=30)

    resp = client.post(
        f"/companies/{company_id}/reports/{report['id']}/investor-update"
    )

    assert resp.status_code == 201
    body = resp.json()
    assert body["stale_sources"] == ["mrr"]
    assert body["drafted"] is True


def test_post_investor_update_returns_502_when_drafting_service_is_unavailable(monkeypatch):
    """The router's ChatCompletionsError -> 502 branch: a failed/unreach-
    able chat-completions call must surface as a retryable 502, not a
    500 or a silently-empty draft -- same translation report_edits.py
    performs for the identical underlying failure."""
    company_id = _create_company()
    record_reading(company_id, "mrr", date(2026, 12, 1), 12_000.0)
    report = _create_report(company_id, {"mrr": "Monthly Recurring Revenue"})

    async def _failing_complete(prompt: str) -> str:
        raise chat_completions_module.ChatCompletionsError("connection reset")

    monkeypatch.setattr(chat_completions_module, "complete", _failing_complete)

    resp = client.post(
        f"/companies/{company_id}/reports/{report['id']}/investor-update"
    )

    assert resp.status_code == 502
    assert "unavailable" in resp.json()["detail"].lower()


def test_post_investor_update_returns_422_when_model_reply_tampers_with_a_locked_number(
    monkeypatch,
):
    """The router's ValueError -> 422 branch: a model reply that drops a
    figure's locked placeholder and free-types its own number must be
    rejected with the same structural 422 app/routers/report_edits.py
    already uses for this failure, not served or silently dropped."""
    company_id = _create_company()
    record_reading(company_id, "mrr", date(2026, 12, 1), 12_000.0)
    report = _create_report(company_id, {"mrr": "Monthly Recurring Revenue"})

    async def _tampering_complete(prompt: str) -> str:
        return "Revenue grew to $99,999 this month, a huge leap."

    monkeypatch.setattr(chat_completions_module, "complete", _tampering_complete)

    resp = client.post(
        f"/companies/{company_id}/reports/{report['id']}/investor-update"
    )

    assert resp.status_code == 422
    assert "99999" not in resp.text.replace(",", "")


def test_is_stale_returns_false_for_a_figure_with_no_pulled_at():
    """Direct unit coverage: `_is_stale`'s own docstring guarantee -- a
    figure with no `pulled_at` at all is classified as a gap elsewhere
    (check_freshness's `value is None` branch), never double-counted as
    stale too. In practice `check_freshness` never calls `_is_stale` for
    such a figure (the `elif` only runs when `value is not None`, and a
    recorded value always carries a real `pulled_at`), so this guard is
    only exercised by calling the function directly."""
    from app.stores.investor_update import _is_stale

    result = _is_stale(None, now=datetime.now(timezone.utc))

    assert result is False


def test_post_investor_update_is_isolated_per_company_row_level_security():
    company_a = _create_company("Company A")
    company_b = _create_company("Company B")
    record_reading(company_a, "mrr", date(2026, 12, 1), 12_000.0)
    report = _create_report(company_a, {"mrr": "Monthly Recurring Revenue"})

    # Company B must never reach Company A's report through its own id.
    resp = client.post(
        f"/companies/{company_b}/reports/{report['id']}/investor-update"
    )
    assert resp.status_code == 404
