"""SD-53: As a founder, I want a help offer next to a real gap, so that I
know where AINative can help.

Acceptance criteria under test:
- An offer appears beside a missing connector, a data gap or a coach
  finding.
- It names the specific gap and never shows when the gap is not real.

Plus the definition-of-done's row-level security test: one company's help
offers must never be visible through another company's id.

Endpoint: GET /companies/{id}/help-offers
"""
from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.connectors.base import BaseConnector
from app.connectors.registry import CONNECTOR_REGISTRY, register_connector
from app.main import app
from app.stores.companies import companies_store
from app.stores.kpi_history import kpi_history_store, record_reading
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


@register_connector
class _AlwaysUnreachableConnector(BaseConnector):
    """Registered only for this test module's own use: always reports
    not connected, so this module can deterministically prove the
    missing-connector offer appears for a real gap."""

    tool = "help-offers-test-unreachable-tool"

    async def test_connection(self) -> bool:
        return False

    async def fetch_rows(self):
        return
        yield  # pragma: no cover - async generator requires a yield


@register_connector
class _AlwaysReachableConnector(BaseConnector):
    """Registered only for this test module's own use: always reports
    connected, so this module can prove a connected tool never produces
    a missing-connector offer (AC: 'never shows when the gap is not
    real')."""

    tool = "help-offers-test-reachable-tool"

    async def test_connection(self) -> bool:
        return True

    async def fetch_rows(self):
        return
        yield  # pragma: no cover - async generator requires a yield


def _override_verified_user():
    return VERIFIED_USER


def setup_function():
    companies_store.clear()
    kpi_history_store.clear()
    reports_store.clear()
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    kpi_history_store.clear()
    reports_store.clear()


def _create_company(name: str = "Acme Inc") -> str:
    resp = client.post("/companies", json={"name": name})
    return resp.json()["id"]


# --- GET /companies/{id}/help-offers --------------------------------------


def test_get_help_offers_requires_authentication():
    company_id = _create_company()
    app.dependency_overrides.pop(require_ainative_user, None)

    resp = client.get(f"/companies/{company_id}/help-offers")

    assert resp.status_code in (401, 403)


def test_get_help_offers_404s_for_unknown_company():
    resp = client.get("/companies/does-not-exist/help-offers")

    assert resp.status_code == 404


def test_an_offer_appears_beside_a_missing_connector():
    """AC: 'An offer appears beside a missing connector.' The always-
    unreachable test connector is registered and never configured with a
    credential, so it is a real, current gap."""
    company_id = _create_company()

    resp = client.get(f"/companies/{company_id}/help-offers")

    assert resp.status_code == 200
    offers = resp.json()["offers"]
    missing_connector_offers = [o for o in offers if o["gap_type"] == "missing_connector"]
    tools_named = {o["detail"] for o in missing_connector_offers}
    assert any("help-offers-test-unreachable-tool" in detail for detail in tools_named)


def test_a_connected_connector_never_produces_a_missing_connector_offer():
    """AC: 'never shows when the gap is not real.' The always-reachable
    test connector is never missing, so it must never appear as a gap."""
    company_id = _create_company()

    resp = client.get(f"/companies/{company_id}/help-offers")

    assert resp.status_code == 200
    offers = resp.json()["offers"]
    tools_named = " ".join(o["detail"] for o in offers if o["gap_type"] == "missing_connector")
    assert "help-offers-test-reachable-tool" not in tools_named


def test_an_offer_appears_beside_a_report_data_gap():
    """AC: 'An offer appears beside... a data gap.' A report built for a
    KPI with no saved reading yet has figure.value None (reports.py's own
    missing-figure contract) — a real gap."""
    company_id = _create_company()
    client.post(
        f"/companies/{company_id}/reports",
        json={"period": "2026-12", "kpis": {"mrr": "Monthly Recurring Revenue"}},
    )

    resp = client.get(f"/companies/{company_id}/help-offers")

    assert resp.status_code == 200
    offers = resp.json()["offers"]
    data_gap_offers = [o for o in offers if o["gap_type"] == "report_data_gap"]
    assert any("Monthly Recurring Revenue" in o["title"] for o in data_gap_offers)
    assert any("mrr" in o["detail"] for o in data_gap_offers)


def test_a_report_figure_with_a_real_number_never_produces_a_data_gap_offer():
    """AC: 'never shows when the gap is not real.' Once a real reading is
    saved for the KPI, the figure has a value and must not be reported as
    a gap."""
    company_id = _create_company()
    record_reading(company_id, kpi="mrr", week_of="2026-12-01", value=10000.0)
    client.post(
        f"/companies/{company_id}/reports",
        json={"period": "2026-12", "kpis": {"mrr": "Monthly Recurring Revenue"}},
    )

    resp = client.get(f"/companies/{company_id}/help-offers")

    assert resp.status_code == 200
    offers = resp.json()["offers"]
    data_gap_offers = [o for o in offers if o["gap_type"] == "report_data_gap"]
    assert data_gap_offers == []


def test_no_coach_finding_offers_when_no_coach_findings_exist():
    """AC: 'never shows when the gap is not real.' No coach-finding
    producer story (SD-41 to SD-48) has landed in this repo yet, so there
    is no real coach-finding data — the endpoint must never fabricate a
    coach_finding offer."""
    company_id = _create_company()

    resp = client.get(f"/companies/{company_id}/help-offers")

    assert resp.status_code == 200
    offers = resp.json()["offers"]
    assert [o for o in offers if o["gap_type"] == "coach_finding"] == []


def test_help_offers_are_scoped_to_their_own_company_row_level_security():
    """DoD: 'Row-level security test passes.' Company B's real gaps (a
    missing connector, a report data gap) must never be visible through
    company A's id, and vice versa."""
    company_a = _create_company("Company A")
    company_b = _create_company("Company B")

    client.post(
        f"/companies/{company_b}/reports",
        json={"period": "2026-12", "kpis": {"mrr": "Monthly Recurring Revenue"}},
    )

    resp_a = client.get(f"/companies/{company_a}/help-offers")
    resp_b = client.get(f"/companies/{company_b}/help-offers")

    assert resp_a.status_code == 200
    assert resp_b.status_code == 200

    offers_a = resp_a.json()["offers"]
    offers_b = resp_b.json()["offers"]

    assert [o for o in offers_a if o["gap_type"] == "report_data_gap"] == []
    assert any(o["gap_type"] == "report_data_gap" for o in offers_b)
