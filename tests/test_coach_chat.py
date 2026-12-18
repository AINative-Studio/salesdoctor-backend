"""SD-89 (narrow slice): As a coach, I want an ask-the-coach chat, so that
I can ask why a number moved.

Acceptance criteria (issue #96):
- Answers cite their sources and use the knowledge graph.
- Nothing is invented.

Endpoint: POST /companies/{id}/coach/messages

Scope: see app/metrics/coach_answers.py's module docstring. This covers
only the KPI-explanation half ("why did this number move"), grounded
strictly in this company's own stored KPI history
(app/stores/kpi_history.py). The Rulebook-grounded half (what a rule
says to do about it) is explicit follow-up gated on SD-41's content and
is not exercised here.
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

OUTSIDER = {**OWNER, "email": "outsider@example.com", "user_id": "22222222-2222-2222-2222-222222222222"}

_current_user = OWNER


def _override_verified_user():
    return _current_user


def setup_function():
    global _current_user
    _current_user = OWNER
    companies_store.clear()
    kpi_history_store.clear()
    members_store.clear()
    investors_store.clear()
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    kpi_history_store.clear()
    members_store.clear()
    investors_store.clear()


def _create_company(name="Acme Inc"):
    resp = client.post("/companies", json={"name": name})
    assert resp.status_code == 201
    return resp.json()


def test_ask_coach_explains_a_kpi_that_moved_citing_real_readings():
    """AC: 'Answers cite their sources' — the response must list the real
    stored readings the explanation is grounded in."""
    company = _create_company()
    record_reading(company["id"], "mrr", date(2026, 12, 7), 10_000.0)
    record_reading(company["id"], "mrr", date(2026, 12, 14), 12_000.0)

    resp = client.post(
        f"/companies/{company['id']}/coach/messages",
        json={"question": "why did mrr move?", "kpi": "mrr"},
    )

    assert resp.status_code == 200
    body = resp.json()
    assert body["kpi"] == "mrr"
    assert body["answerable"] is True
    assert "mrr" in body["message"]
    assert body["citations"] == [
        {"week_of": "2026-12-07", "value": 10_000.0},
        {"week_of": "2026-12-14", "value": 12_000.0},
    ]
    assert body["absolute_delta"] == 2_000.0
    assert body["percent_delta"] == 20.0


def test_ask_coach_refuses_rather_than_invent_when_no_readings_exist():
    """AC: 'Nothing is invented' — a KPI with zero stored history must get
    an explicit refusal, never a fabricated explanation."""
    company = _create_company()

    resp = client.post(
        f"/companies/{company['id']}/coach/messages",
        json={"question": "why did churn move?", "kpi": "churn"},
    )

    assert resp.status_code == 200
    body = resp.json()
    assert body["answerable"] is False
    assert body["citations"] == []
    assert body["absolute_delta"] is None
    assert body["percent_delta"] is None


def test_ask_coach_refuses_with_only_one_reading_but_still_cites_it():
    company = _create_company()
    record_reading(company["id"], "mrr", date(2026, 12, 14), 12_000.0)

    resp = client.post(
        f"/companies/{company['id']}/coach/messages",
        json={"question": "why did mrr move?", "kpi": "mrr"},
    )

    body = resp.json()
    assert body["answerable"] is False
    assert body["citations"] == [{"week_of": "2026-12-14", "value": 12_000.0}]


def test_ask_coach_requires_a_kpi_scoped_to_this_company_row_level_security():
    """Row-level security: company A's KPI history must never leak into an
    answer composed for company B, even when both are asked about the
    same KPI name."""
    company_a = _create_company("Company A")
    company_b = _create_company("Company B")
    record_reading(company_a["id"], "mrr", date(2026, 12, 7), 999_000.0)
    record_reading(company_a["id"], "mrr", date(2026, 12, 14), 999_500.0)

    resp = client.post(
        f"/companies/{company_b['id']}/coach/messages",
        json={"question": "why did mrr move?", "kpi": "mrr"},
    )

    body = resp.json()
    assert body["answerable"] is False
    assert body["citations"] == []


def test_ask_coach_404s_for_unknown_company():
    resp = client.post(
        "/companies/does-not-exist/coach/messages",
        json={"question": "why did mrr move?", "kpi": "mrr"},
    )
    assert resp.status_code == 404


def test_ask_coach_requires_authentication():
    company = _create_company()
    app.dependency_overrides.pop(require_ainative_user, None)

    resp = client.post(
        f"/companies/{company['id']}/coach/messages",
        json={"question": "why did mrr move?", "kpi": "mrr"},
    )

    assert resp.status_code == 401


def test_ask_coach_rejects_a_non_member_non_investor():
    """Same member-or-active-investor access rule as kpi_trend (SD-81):
    an authenticated AINative user who is neither gets 403."""
    company = _create_company()
    record_reading(company["id"], "mrr", date(2026, 12, 7), 10_000.0)
    record_reading(company["id"], "mrr", date(2026, 12, 14), 12_000.0)

    global _current_user
    _current_user = OUTSIDER

    resp = client.post(
        f"/companies/{company['id']}/coach/messages",
        json={"question": "why did mrr move?", "kpi": "mrr"},
    )

    assert resp.status_code == 403
