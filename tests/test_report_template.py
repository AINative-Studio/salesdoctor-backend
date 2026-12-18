"""SD-71: As a founder, I want a report template, so that every month has
the same sections.

Acceptance criteria under test:
- The template holds the standard sections and can be changed.
- Section order can change.

Plus the definition-of-done's row-level security test: one company's
report-template configuration must never be visible, nor editable,
through another company's id.

"Code to reuse" on the SD-71 issue says core's ledger reporting.py has no
template/section concept and nothing else in this repo has one either —
confirmed by reading that file. Build new, following the same
GET-returns-defaults / PUT-replaces-config shape as app/stores and
app/routers/cleaning_rules.py (SD-14).
"""
import uuid

from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.main import app
from app.stores.companies import companies_store
from app.stores.report_template import report_template_store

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
    report_template_store.clear()
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    report_template_store.clear()


def _create_company(name: str = "Acme Inc") -> str:
    resp = client.post("/companies", json={"name": name})
    return resp.json()["id"]


# --- GET /companies/{id}/report-template --------------------------------


def test_get_report_template_requires_authentication():
    company_id = _create_company()
    app.dependency_overrides.pop(require_ainative_user, None)
    resp = client.get(f"/companies/{company_id}/report-template")
    assert resp.status_code == 401


def test_get_report_template_unknown_company_returns_404():
    resp = client.get(f"/companies/{uuid.uuid4()}/report-template")
    assert resp.status_code == 404


def test_get_report_template_returns_standard_sections_for_a_new_company():
    """AC: The template holds the standard sections."""
    company_id = _create_company()
    resp = client.get(f"/companies/{company_id}/report-template")
    assert resp.status_code == 200
    body = resp.json()

    assert "sections" in body
    section_ids = [s["id"] for s in body["sections"]]
    # The standard investor-update sections every month ships with.
    for expected in ["headline_kpis", "highlights", "lowlights", "asks"]:
        assert expected in section_ids


def test_get_report_template_sections_are_ordered_by_order_field():
    company_id = _create_company()
    resp = client.get(f"/companies/{company_id}/report-template")
    body = resp.json()
    orders = [s["order"] for s in body["sections"]]
    assert orders == sorted(orders)


# --- PUT /companies/{id}/report-template --------------------------------


def test_put_report_template_requires_authentication():
    company_id = _create_company()
    app.dependency_overrides.pop(require_ainative_user, None)
    resp = client.put(f"/companies/{company_id}/report-template", json={"sections": []})
    assert resp.status_code == 401


def test_put_report_template_unknown_company_returns_404():
    resp = client.put(
        f"/companies/{uuid.uuid4()}/report-template",
        json={"sections": []},
    )
    assert resp.status_code == 404


def test_put_report_template_saves_company_specific_sections():
    """AC: The template ... can be changed."""
    company_id = _create_company()
    body = {
        "sections": [
            {"id": "headline_kpis", "title": "Headline KPIs", "order": 1, "enabled": True},
            {"id": "highlights", "title": "Highlights", "order": 2, "enabled": False},
            {"id": "custom_section", "title": "Fundraising Update", "order": 3, "enabled": True},
        ]
    }
    resp = client.put(f"/companies/{company_id}/report-template", json=body)
    assert resp.status_code == 200

    saved = client.get(f"/companies/{company_id}/report-template").json()
    by_id = {s["id"]: s for s in saved["sections"]}
    assert by_id["highlights"]["enabled"] is False
    assert by_id["custom_section"]["title"] == "Fundraising Update"


def test_put_report_template_can_change_section_order():
    """AC: Section order can change."""
    company_id = _create_company()
    body = {
        "sections": [
            {"id": "asks", "title": "Asks", "order": 1, "enabled": True},
            {"id": "headline_kpis", "title": "Headline KPIs", "order": 2, "enabled": True},
        ]
    }
    resp = client.put(f"/companies/{company_id}/report-template", json=body)
    assert resp.status_code == 200

    saved = client.get(f"/companies/{company_id}/report-template").json()
    ordered_ids = [s["id"] for s in sorted(saved["sections"], key=lambda s: s["order"])]
    assert ordered_ids == ["asks", "headline_kpis"]


# --- DoD: row-level security test ---------------------------------------


def test_report_template_is_isolated_per_company_row_level_security():
    """DoD: Row-level security test passes.

    Company A's saved report-template config must never be visible, nor
    editable, through Company B's id.
    """
    company_a = _create_company("Company A")
    company_b = _create_company("Company B")

    client.put(
        f"/companies/{company_a}/report-template",
        json={
            "sections": [
                {"id": "headline_kpis", "title": "Headline KPIs", "order": 1, "enabled": False},
                {"id": "custom_section", "title": "Company A Only", "order": 2, "enabled": True},
            ]
        },
    )

    template_a = client.get(f"/companies/{company_a}/report-template").json()
    template_b = client.get(f"/companies/{company_b}/report-template").json()

    ids_a = {s["id"] for s in template_a["sections"]}
    ids_b = {s["id"] for s in template_b["sections"]}
    assert "custom_section" in ids_a
    # Company B never sees company A's edits — it still has the defaults.
    assert "custom_section" not in ids_b

    resp_wrong_id = client.get(f"/companies/{uuid.uuid4()}/report-template")
    assert resp_wrong_id.status_code == 404
