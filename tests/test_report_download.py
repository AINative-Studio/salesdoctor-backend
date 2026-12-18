"""SD-77: As a founder, I want approved reports kept, so that I can find
them later.

Acceptance criteria under test:
- Each approved report and its figures are stored and downloadable as a
  spreadsheet.

Plus the definition-of-done's row-level security test: one company's
report download must never be reachable, nor visible, through another
company's id.

Endpoint:
- GET /companies/{id}/reports/{report_id}/download

"Code to reuse" on the SD-77 issue names core's ledger reporting.py
`download_report` endpoint. Read directly
(core/src/backend/app/api/v1/ledger/reporting.py) and confirmed: it
returns the report as CSV (``media_type="text/csv"``, a
``Content-Disposition: attachment`` header), not an .xlsx workbook — CSV
is itself a spreadsheet format (opens directly in Excel/Sheets/Numbers),
so this story's AC ("downloadable as a spreadsheet") is satisfied by the
same CSV shape, built from this repo's own already-saved
``Report.figures`` (app/stores/reports.py, SD-72) rather than any new
number source.

"Each **approved** report" in the AC is enforced here, not left to the
caller to remember — an unapproved report's download is rejected with
409, same pattern as app/routers/report_recipients.py's "only the
approved version sends" 409 (SD-76).
"""
import csv
import io
import uuid

from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.connectors import document_signatures as document_signatures_module
from app.main import app
from app.stores.companies import companies_store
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
    reports_store.clear()
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    reports_store.clear()


def _create_company(name: str = "Acme Inc") -> str:
    resp = client.post("/companies", json={"name": name})
    return resp.json()["id"]


def _create_report(company_id: str, period: str = "2026-12", kpis: dict | None = None) -> str:
    resp = client.post(
        f"/companies/{company_id}/reports",
        json={"period": period, "kpis": kpis or {}},
    )
    return resp.json()["id"]


def _stub_signature_service(monkeypatch, *, reference: str = "sig_test_ref_123", signed_at: str = "2026-12-18T10:00:00+00:00"):
    async def _fake_create(**kwargs):
        return {
            "id": str(uuid.uuid4()),
            "signing_reference": reference,
            "status": "pending",
            "document_id": kwargs["document_id"],
            "document_version": kwargs["document_version"],
            "signer_name": kwargs["signer_name"],
            "signer_email": kwargs["signer_email"],
        }

    async def _fake_sign(**kwargs):
        return {
            "id": str(uuid.uuid4()),
            "signing_reference": kwargs["signing_reference"],
            "status": "signed",
            "typed_full_name": kwargs["typed_full_name"],
            "signed_at": signed_at,
        }

    monkeypatch.setattr(document_signatures_module, "create_signature_request", _fake_create)
    monkeypatch.setattr(document_signatures_module, "sign_request", _fake_sign)


def _approve_report(company_id: str, report_id: str, monkeypatch) -> None:
    _stub_signature_service(monkeypatch)
    resp = client.post(
        f"/companies/{company_id}/reports/{report_id}/approve",
        json={"approver_name": "Jane Founder", "approver_email": "jane@example.com"},
    )
    assert resp.status_code == 200


# --- GET /companies/{id}/reports/{report_id}/download ----------------------


def test_download_requires_authentication():
    company_id = _create_company()
    report_id = _create_report(company_id)
    app.dependency_overrides.pop(require_ainative_user, None)

    resp = client.get(f"/companies/{company_id}/reports/{report_id}/download")
    assert resp.status_code == 401


def test_download_unknown_company_returns_404():
    resp = client.get(
        f"/companies/{uuid.uuid4()}/reports/{uuid.uuid4()}/download"
    )
    assert resp.status_code == 404


def test_download_unknown_report_returns_404():
    company_id = _create_company()
    resp = client.get(f"/companies/{company_id}/reports/{uuid.uuid4()}/download")
    assert resp.status_code == 404


def test_download_unapproved_report_returns_409():
    """AC: 'Each approved report ... is ... downloadable.' An unapproved
    report is rejected rather than silently downloaded."""
    company_id = _create_company()
    report_id = _create_report(company_id)

    resp = client.get(f"/companies/{company_id}/reports/{report_id}/download")
    assert resp.status_code == 409


def test_download_approved_report_returns_csv_spreadsheet(monkeypatch):
    """AC: 'Each approved report and its figures are stored and
    downloadable as a spreadsheet.'"""
    company_id = _create_company()
    report_id = _create_report(
        company_id, period="2026-12", kpis={"mrr": "Monthly Recurring Revenue"}
    )
    _approve_report(company_id, report_id, monkeypatch)

    resp = client.get(f"/companies/{company_id}/reports/{report_id}/download")

    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/csv")
    assert "attachment" in resp.headers["content-disposition"]
    assert report_id in resp.headers["content-disposition"] or "2026-12" in resp.headers["content-disposition"]

    rows = list(csv.reader(io.StringIO(resp.text)))
    header = rows[0]
    assert "label" in header
    assert "value" in header
    assert "source" in header

    body_rows = rows[1:]
    assert any(row[header.index("label")] == "Monthly Recurring Revenue" for row in body_rows)


def test_download_missing_figure_shows_as_missing_not_zero(monkeypatch):
    """code-quality.md: 'a value that couldn't be computed shows as
    missing, never silently as zero.' A KPI with no saved reading yet
    must show as missing in the CSV, not a fabricated 0."""
    company_id = _create_company()
    report_id = _create_report(
        company_id, period="2026-12", kpis={"arr": "Annual Recurring Revenue"}
    )
    _approve_report(company_id, report_id, monkeypatch)

    resp = client.get(f"/companies/{company_id}/reports/{report_id}/download")
    assert resp.status_code == 200

    rows = list(csv.reader(io.StringIO(resp.text)))
    header = rows[0]
    body_rows = rows[1:]
    arr_row = next(row for row in body_rows if row[header.index("label")] == "Annual Recurring Revenue")
    assert arr_row[header.index("value")] == "missing"


def test_download_is_isolated_per_company_row_level_security(monkeypatch):
    """DoD: Row-level security test passes.

    Company A's approved report must never be downloadable, nor
    reachable at all, through Company B's id.
    """
    company_a = _create_company("Company A")
    company_b = _create_company("Company B")
    report_a = _create_report(company_a)
    _approve_report(company_a, report_a, monkeypatch)

    # Company A can download its own approved report fine.
    ok = client.get(f"/companies/{company_a}/reports/{report_a}/download")
    assert ok.status_code == 200

    # The same report id is unreachable through Company B's id.
    cross_tenant = client.get(f"/companies/{company_b}/reports/{report_a}/download")
    assert cross_tenant.status_code == 404
