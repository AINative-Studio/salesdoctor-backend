"""SD-25: As a user, I want to export the scorecard, so that I can
share it.

Acceptance criteria:
- GET /companies/{id}/kpis/export returns the current KPI view (SD-19's
  six headline KPIs) as a CSV export and a PDF export, each with the
  same labels the scorecard itself returns.

Endpoint: GET /companies/{id}/kpis/export?format=csv|pdf

This reuses SD-19's own calculation path (app/routers/kpis.py's
`get_scorecard`) rather than recomputing the six headline KPIs a second
time — the export is a different rendering of the same numbers, never a
second source of truth for them (DoD: "No AI arithmetic" — nothing here
computes a KPI value; it only formats numbers `get_scorecard` already
produced).

CSV formatting follows app/routers/reports.py's existing convention
exactly (`csv.writer`, the literal string "missing" for any value that
couldn't be computed, never a fabricated 0 per code-quality.md) so a
reader of this repo's exports sees the same formatting everywhere.

PDF formatting: this repo has no PDF library and no prior PDF code
("Code to reuse: None found for PDF" per the issue). fpdf2 was picked —
pure Python, no system/binary dependencies (unlike WeasyPrint, which
needs Pango/Cairo), MIT-licensed, and the simplest API that still
supports a basic table layout, for a story whose AC only asks for the
same label/value pairs the CSV already carries, not pagination or rich
styling.

Row-level security (DoD): the export endpoint 404s on an unknown
company's id and must never return another company's figures.
"""
import csv
import io

from fastapi.testclient import TestClient
from pypdf import PdfReader

from app.auth.ainative_auth import require_ainative_user
from app.main import app
from app.stores.companies import companies_store
from app.stores.crm_records import crm_records_store, upsert_record
from app.stores.kpi_history import kpi_history_store
from app.stores.kpis import kpi_goals_store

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
    crm_records_store.clear()
    kpi_history_store.clear()
    kpi_goals_store.clear()
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    crm_records_store.clear()
    kpi_history_store.clear()
    kpi_goals_store.clear()


def _create_company(name="Acme Inc"):
    resp = client.post("/companies", json={"name": name})
    assert resp.status_code == 201
    return resp.json()


def _active_subscription(external_id="sub_1", amount=10_000, interval="month", created="2026-01-01T00:00:00+00:00"):
    return {
        "record_type": "subscription",
        "external_id": external_id,
        "status": "active",
        "customer": f"cus_{external_id}",
        "created": created,
        "canceled_at": None,
        "amount": amount,
        "currency": "usd",
        "interval": interval,
    }


def _scorecard_rows(company_id):
    resp = client.get(f"/companies/{company_id}/kpis")
    assert resp.status_code == 200
    return resp.json()["kpis"]


def test_csv_export_returns_a_csv_attachment():
    company = _create_company()

    resp = client.get(f"/companies/{company['id']}/kpis/export", params={"format": "csv"})

    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/csv")
    assert "attachment" in resp.headers["content-disposition"]
    assert "kpis-" in resp.headers["content-disposition"]
    assert ".csv" in resp.headers["content-disposition"]


def test_csv_export_defaults_to_csv_when_no_format_given():
    company = _create_company()

    resp = client.get(f"/companies/{company['id']}/kpis/export")

    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/csv")


def test_csv_export_contains_every_headline_kpi_label_and_value():
    company = _create_company()
    upsert_record(company["id"], "stripe", "subscription", "sub_1", _active_subscription(amount=10_000))

    resp = client.get(f"/companies/{company['id']}/kpis/export", params={"format": "csv"})

    reader = csv.reader(io.StringIO(resp.content.decode("utf-8")))
    rows = list(reader)
    assert rows[0] == ["label", "kpi", "value", "goal", "change", "status", "source"]

    scorecard = _scorecard_rows(company["id"])
    data_rows = rows[1:]
    assert len(data_rows) == len(scorecard)
    for kpi in scorecard:
        matching = next(r for r in data_rows if r[1] == kpi["kpi"])
        assert matching[0] == kpi["label"]


def test_csv_export_renders_a_missing_value_as_the_literal_string_missing():
    """DoD / code-quality.md: 'a value that couldn't be computed shows
    as missing, never silently as zero.' A brand-new company's GRR (and
    every other KPI) has no source data at all."""
    company = _create_company()

    resp = client.get(f"/companies/{company['id']}/kpis/export", params={"format": "csv"})

    reader = csv.reader(io.StringIO(resp.content.decode("utf-8")))
    rows = list(reader)
    for row in rows[1:]:
        assert row[2] == "missing"
        assert row[3] == "missing"  # goal
        assert row[4] == "missing"  # change


def test_csv_export_renders_a_real_value_as_a_plain_number_not_missing():
    company = _create_company()
    upsert_record(company["id"], "stripe", "subscription", "sub_1", _active_subscription(amount=10_000))

    resp = client.get(f"/companies/{company['id']}/kpis/export", params={"format": "csv"})

    reader = csv.reader(io.StringIO(resp.content.decode("utf-8")))
    rows = list(reader)
    mrr_row = next(r for r in rows[1:] if r[1] == "mrr")
    assert mrr_row[2] == "100.0"
    assert mrr_row[3] == "missing"  # no goal set yet (SD-24)


def test_csv_export_includes_a_stored_goal_when_one_has_been_set():
    company = _create_company()
    upsert_record(company["id"], "stripe", "subscription", "sub_1", _active_subscription(amount=10_000))
    kpi_goals_store[(company["id"], "mrr")] = 50.0

    resp = client.get(f"/companies/{company['id']}/kpis/export", params={"format": "csv"})

    reader = csv.reader(io.StringIO(resp.content.decode("utf-8")))
    rows = list(reader)
    mrr_row = next(r for r in rows[1:] if r[1] == "mrr")
    assert mrr_row[3] == "50.0"
    assert mrr_row[5] == "on_track"


def test_pdf_export_returns_a_pdf_attachment():
    company = _create_company()

    resp = client.get(f"/companies/{company['id']}/kpis/export", params={"format": "pdf"})

    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/pdf"
    assert "attachment" in resp.headers["content-disposition"]
    assert ".pdf" in resp.headers["content-disposition"]
    assert resp.content[:4] == b"%PDF"


def test_pdf_export_contains_every_headline_kpi_label_and_value():
    company = _create_company()
    upsert_record(company["id"], "stripe", "subscription", "sub_1", _active_subscription(amount=10_000))

    resp = client.get(f"/companies/{company['id']}/kpis/export", params={"format": "pdf"})

    reader = PdfReader(io.BytesIO(resp.content))
    text = "\n".join(page.extract_text() for page in reader.pages)

    scorecard = _scorecard_rows(company["id"])
    for kpi in scorecard:
        assert kpi["label"] in text
    assert "100.0" in text  # MRR value


def test_pdf_export_renders_a_missing_value_as_the_literal_string_missing():
    company = _create_company()

    resp = client.get(f"/companies/{company['id']}/kpis/export", params={"format": "pdf"})

    reader = PdfReader(io.BytesIO(resp.content))
    text = "\n".join(page.extract_text() for page in reader.pages)
    assert "missing" in text
    assert text.count("missing") >= 6  # every KPI's value is missing


def test_unsupported_format_returns_422():
    company = _create_company()

    resp = client.get(f"/companies/{company['id']}/kpis/export", params={"format": "xlsx"})

    assert resp.status_code == 422


def test_unknown_company_returns_404_for_csv():
    resp = client.get("/companies/does-not-exist/kpis/export", params={"format": "csv"})
    assert resp.status_code == 404


def test_unknown_company_returns_404_for_pdf():
    resp = client.get("/companies/does-not-exist/kpis/export", params={"format": "pdf"})
    assert resp.status_code == 404


def test_export_is_scoped_strictly_by_company_id_row_level_security():
    company_a = _create_company("Company A")
    company_b = _create_company("Company B")
    upsert_record(company_a["id"], "stripe", "subscription", "sub_1", _active_subscription(amount=10_000))
    upsert_record(company_b["id"], "stripe", "subscription", "sub_1", _active_subscription(amount=99_999))

    resp_a = client.get(f"/companies/{company_a['id']}/kpis/export", params={"format": "csv"})
    resp_b = client.get(f"/companies/{company_b['id']}/kpis/export", params={"format": "csv"})

    rows_a = list(csv.reader(io.StringIO(resp_a.content.decode("utf-8"))))
    rows_b = list(csv.reader(io.StringIO(resp_b.content.decode("utf-8"))))
    mrr_a = next(r for r in rows_a[1:] if r[1] == "mrr")
    mrr_b = next(r for r in rows_b[1:] if r[1] == "mrr")
    assert mrr_a[2] == "100.0"
    assert mrr_b[2] == "999.99"


def test_requires_authentication():
    app.dependency_overrides.pop(require_ainative_user, None)
    try:
        resp = client.get("/companies/any-id/kpis/export")
        assert resp.status_code == 401
    finally:
        app.dependency_overrides[require_ainative_user] = _override_verified_user
