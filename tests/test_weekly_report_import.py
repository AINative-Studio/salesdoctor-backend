"""SD-17: POST /companies/{id}/imports/weekly-report

Story: As a CEO, I want to paste my weekly report during the switchover,
so that numbers match what we use today.

Acceptance criteria under test:
- A pasted report is saved with its date.
- Its numbers show on the scorecard labeled as imported.

Plus the definition-of-done's row-level security test: one company's
imported reports must never be visible through another company's id.

Note on scope: the real KPI scorecard (GET /companies/{id}/kpis) is a
separate, not-yet-built story (SD-19). "Show on the scorecard labeled as
imported" is covered here by a read endpoint
(GET /companies/{id}/imports/weekly-report) that returns the saved
numbers tagged with source="imported" and the report date — the shape
SD-19's scorecard will read from once it exists. This story does not
reach into SD-19's unbuilt KPI calculation.
"""
import uuid

from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.main import app
from app.stores.companies import companies_store
from app.stores.weekly_report_imports import weekly_report_imports_store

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
    weekly_report_imports_store.clear()
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    weekly_report_imports_store.clear()


def _create_company(name: str = "Acme Inc") -> str:
    resp = client.post("/companies", json={"name": name})
    return resp.json()["id"]


def _paste_body(**overrides):
    body = {
        "report_date": "2026-12-15",
        "numbers": {"revenue": 125000.0, "new_customers": 12, "churn": 2},
    }
    body.update(overrides)
    return body


def test_import_unknown_company_returns_404():
    resp = client.post(
        f"/companies/{uuid.uuid4()}/imports/weekly-report", json=_paste_body()
    )
    assert resp.status_code == 404


def test_import_requires_authentication():
    company_id = _create_company()
    app.dependency_overrides.pop(require_ainative_user, None)
    resp = client.post(
        f"/companies/{company_id}/imports/weekly-report", json=_paste_body()
    )
    assert resp.status_code == 401


def test_pasted_report_is_saved_with_its_date():
    """AC: A pasted report is saved with its date."""
    company_id = _create_company()

    resp = client.post(
        f"/companies/{company_id}/imports/weekly-report",
        json=_paste_body(report_date="2026-12-15"),
    )
    assert resp.status_code == 201
    saved = resp.json()
    assert saved["report_date"] == "2026-12-15"
    assert saved["numbers"] == {"revenue": 125000.0, "new_customers": 12, "churn": 2}
    assert saved["id"]

    # Saved means retrievable, not just echoed back on the response.
    listing = client.get(f"/companies/{company_id}/imports/weekly-report")
    assert listing.status_code == 200
    reports = listing.json()["reports"]
    assert len(reports) == 1
    assert reports[0]["report_date"] == "2026-12-15"
    assert reports[0]["numbers"]["revenue"] == 125000.0


def test_imported_numbers_are_labeled_as_imported_on_the_scorecard_feed():
    """AC: Its numbers show on the scorecard labeled as imported.

    SD-19's scorecard isn't built yet, so this checks the shape it will
    read: every number from a pasted report carries source="imported".
    """
    company_id = _create_company()
    client.post(
        f"/companies/{company_id}/imports/weekly-report",
        json=_paste_body(),
    )

    resp = client.get(f"/companies/{company_id}/imports/weekly-report")
    assert resp.status_code == 200
    reports = resp.json()["reports"]
    assert len(reports) == 1
    assert reports[0]["source"] == "imported"


def test_rejects_empty_numbers():
    company_id = _create_company()
    resp = client.post(
        f"/companies/{company_id}/imports/weekly-report",
        json=_paste_body(numbers={}),
    )
    assert resp.status_code == 422


def test_rejects_invalid_date():
    company_id = _create_company()
    resp = client.post(
        f"/companies/{company_id}/imports/weekly-report",
        json=_paste_body(report_date="not-a-date"),
    )
    assert resp.status_code == 422


def test_multiple_pastes_append_rather_than_overwrite():
    """Pasting two different weeks keeps both — a later paste never
    silently erases an earlier week's imported numbers."""
    company_id = _create_company()
    client.post(
        f"/companies/{company_id}/imports/weekly-report",
        json=_paste_body(report_date="2026-12-08"),
    )
    client.post(
        f"/companies/{company_id}/imports/weekly-report",
        json=_paste_body(report_date="2026-12-15"),
    )

    resp = client.get(f"/companies/{company_id}/imports/weekly-report")
    reports = resp.json()["reports"]
    assert len(reports) == 2
    dates = {r["report_date"] for r in reports}
    assert dates == {"2026-12-08", "2026-12-15"}


def test_weekly_report_imports_are_isolated_per_company_row_level_security():
    """DoD: Row-level security test passes.

    Company A's pasted report must never appear under Company B's id.
    """
    company_a = _create_company("Company A")
    company_b = _create_company("Company B")

    client.post(
        f"/companies/{company_a}/imports/weekly-report",
        json=_paste_body(),
    )

    resp_a = client.get(f"/companies/{company_a}/imports/weekly-report")
    assert len(resp_a.json()["reports"]) == 1

    resp_b = client.get(f"/companies/{company_b}/imports/weekly-report")
    assert resp_b.status_code == 200
    assert resp_b.json()["reports"] == []
