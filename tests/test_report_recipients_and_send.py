"""SD-76: As a founder, I want to send the approved report to my investor
list, so that updates go out on time.

Acceptance criteria under test:
- Only the approved version sends, through Resend, to the saved list.
- The recipient list can be changed.

Plus the definition-of-done's row-level security test: one company's
recipient list and reports must never be readable, editable, nor
sendable, through another company's id.

Endpoints:
- POST /companies/{id}/reports/{report_id}/send
- GET  /companies/{id}/report-recipients
- PUT  /companies/{id}/report-recipients

"Code to reuse" on the SD-76 issue names core's ledger reporting.py
`share_report` as possibly covering "send to list." Read directly
(core/src/backend/app/api/v1/ledger/reporting.py): it is single-link
sharing (`ReportShareResponse`), with no recipient-list concept at all
-- confirmed by the gap analysis's own flag on this story and by reading
the file. Nothing from it is reused here beyond the
GET-returns-defaults / PUT-replaces-config shape this repo already uses
(app/routers/report_template.py, SD-71). Sending itself reuses SD-40's
existing Resend-backed connector (app/connectors/email_send.py) exactly
as app/jobs/daily_moves_email.py (SD-40) already does -- every test here
stubs that connector's `send_email` rather than hitting a real network
call.
"""
import uuid

from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.connectors import email_send as email_send_module
from app.main import app
from app.stores.companies import companies_store
from app.stores.report_recipients import report_recipients_store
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
    report_recipients_store.clear()
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    reports_store.clear()
    report_recipients_store.clear()


def _create_company(name: str = "Acme Inc") -> str:
    resp = client.post("/companies", json={"name": name})
    return resp.json()["id"]


def _create_report(company_id: str, period: str = "2026-12") -> str:
    resp = client.post(
        f"/companies/{company_id}/reports", json={"period": period, "kpis": {}}
    )
    return resp.json()["id"]


def _approve_report(company_id: str, report_id: str, monkeypatch) -> None:
    from app.connectors import document_signatures as document_signatures_module

    async def _fake_create(**kwargs):
        return {"signing_reference": "sig_ref_1", "status": "pending"}

    async def _fake_sign(**kwargs):
        return {"signing_reference": "sig_ref_1", "signed_at": "2026-12-18T10:00:00+00:00"}

    monkeypatch.setattr(document_signatures_module, "create_signature_request", _fake_create)
    monkeypatch.setattr(document_signatures_module, "sign_request", _fake_sign)

    resp = client.post(
        f"/companies/{company_id}/reports/{report_id}/approve",
        json={"approver_name": "Jamie Founder", "approver_email": "jamie@example.com"},
    )
    assert resp.status_code == 200, resp.text


def _stub_send_email(monkeypatch):
    calls: list[dict] = []

    async def _fake_send_email(to_email, subject, html_body):
        calls.append({"to_email": to_email, "subject": subject, "html_body": html_body})

    monkeypatch.setattr(email_send_module, "send_email", _fake_send_email)
    return calls


# --- GET /companies/{id}/report-recipients -------------------------------


def test_get_report_recipients_requires_authentication():
    company_id = _create_company()
    app.dependency_overrides.pop(require_ainative_user, None)
    resp = client.get(f"/companies/{company_id}/report-recipients")
    assert resp.status_code == 401


def test_get_report_recipients_unknown_company_returns_404():
    resp = client.get(f"/companies/{uuid.uuid4()}/report-recipients")
    assert resp.status_code == 404


def test_get_report_recipients_defaults_to_empty_list_for_a_new_company():
    company_id = _create_company()
    resp = client.get(f"/companies/{company_id}/report-recipients")
    assert resp.status_code == 200
    assert resp.json() == {"emails": []}


# --- PUT /companies/{id}/report-recipients -------------------------------


def test_put_report_recipients_requires_authentication():
    company_id = _create_company()
    app.dependency_overrides.pop(require_ainative_user, None)
    resp = client.put(
        f"/companies/{company_id}/report-recipients", json={"emails": []}
    )
    assert resp.status_code == 401


def test_put_report_recipients_unknown_company_returns_404():
    resp = client.put(
        f"/companies/{uuid.uuid4()}/report-recipients",
        json={"emails": ["investor@example.com"]},
    )
    assert resp.status_code == 404


def test_put_report_recipients_saves_the_list():
    """AC: The recipient list can be changed."""
    company_id = _create_company()
    resp = client.put(
        f"/companies/{company_id}/report-recipients",
        json={"emails": ["investor1@example.com", "investor2@example.com"]},
    )
    assert resp.status_code == 200
    assert resp.json() == {
        "emails": ["investor1@example.com", "investor2@example.com"]
    }

    get_resp = client.get(f"/companies/{company_id}/report-recipients")
    assert get_resp.json()["emails"] == [
        "investor1@example.com",
        "investor2@example.com",
    ]


def test_put_report_recipients_rejects_invalid_email():
    company_id = _create_company()
    resp = client.put(
        f"/companies/{company_id}/report-recipients",
        json={"emails": ["not-an-email"]},
    )
    assert resp.status_code == 422


def test_put_report_recipients_can_replace_with_a_shorter_list():
    """AC: The recipient list can be changed -- including removing someone."""
    company_id = _create_company()
    client.put(
        f"/companies/{company_id}/report-recipients",
        json={"emails": ["a@example.com", "b@example.com"]},
    )
    resp = client.put(
        f"/companies/{company_id}/report-recipients",
        json={"emails": ["a@example.com"]},
    )
    assert resp.status_code == 200
    assert resp.json()["emails"] == ["a@example.com"]


def test_report_recipients_are_isolated_per_company():
    """Row-level security: company A's saved list must never be visible
    through company B's id."""
    company_a = _create_company("Company A")
    company_b = _create_company("Company B")

    client.put(
        f"/companies/{company_a}/report-recipients",
        json={"emails": ["a-investor@example.com"]},
    )

    resp = client.get(f"/companies/{company_b}/report-recipients")
    assert resp.json()["emails"] == []


# --- POST /companies/{id}/reports/{report_id}/send -----------------------


def test_send_report_requires_authentication():
    company_id = _create_company()
    report_id = _create_report(company_id)
    app.dependency_overrides.pop(require_ainative_user, None)
    resp = client.post(f"/companies/{company_id}/reports/{report_id}/send")
    assert resp.status_code == 401


def test_send_report_unknown_company_returns_404():
    resp = client.post(f"/companies/{uuid.uuid4()}/reports/{uuid.uuid4()}/send")
    assert resp.status_code == 404


def test_send_report_unknown_report_returns_404():
    company_id = _create_company()
    resp = client.post(f"/companies/{company_id}/reports/{uuid.uuid4()}/send")
    assert resp.status_code == 404


def test_send_report_rejects_an_unapproved_report(monkeypatch):
    """AC: Only the approved version sends."""
    calls = _stub_send_email(monkeypatch)
    company_id = _create_company()
    report_id = _create_report(company_id)
    client.put(
        f"/companies/{company_id}/report-recipients",
        json={"emails": ["investor@example.com"]},
    )

    resp = client.post(f"/companies/{company_id}/reports/{report_id}/send")

    assert resp.status_code == 409
    assert calls == []


def test_send_report_rejects_when_no_recipients_saved(monkeypatch):
    calls = _stub_send_email(monkeypatch)
    company_id = _create_company()
    report_id = _create_report(company_id)
    _approve_report(company_id, report_id, monkeypatch)

    resp = client.post(f"/companies/{company_id}/reports/{report_id}/send")

    assert resp.status_code == 422
    assert calls == []


def test_send_report_sends_the_approved_report_to_every_saved_recipient(monkeypatch):
    """AC: Only the approved version sends, through Resend, to the saved
    list."""
    calls = _stub_send_email(monkeypatch)
    company_id = _create_company()
    report_id = _create_report(company_id, period="2026-12")
    _approve_report(company_id, report_id, monkeypatch)
    client.put(
        f"/companies/{company_id}/report-recipients",
        json={"emails": ["investor1@example.com", "investor2@example.com"]},
    )

    resp = client.post(f"/companies/{company_id}/reports/{report_id}/send")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert sorted(body["sent_to"]) == ["investor1@example.com", "investor2@example.com"]

    assert len(calls) == 2
    sent_addresses = sorted(c["to_email"] for c in calls)
    assert sent_addresses == ["investor1@example.com", "investor2@example.com"]
    # The period identifies which version was sent -- never a different
    # report's content.
    for call in calls:
        assert "2026-12" in call["subject"] or "2026-12" in call["html_body"]


def test_send_report_returns_502_when_the_email_connector_fails(monkeypatch):
    """A failed/unreachable Resend send must surface as a retryable 502,
    not a 500 -- same translation pattern every other connector-backed
    router in this service uses for EmailSendError/ChatCompletionsError/
    etc."""
    company_id = _create_company()
    report_id = _create_report(company_id)
    _approve_report(company_id, report_id, monkeypatch)
    client.put(
        f"/companies/{company_id}/report-recipients",
        json={"emails": ["investor@example.com"]},
    )

    async def _failing_send_email(to_email, subject, html_body):
        raise email_send_module.EmailSendError("connection reset")

    monkeypatch.setattr(email_send_module, "send_email", _failing_send_email)

    resp = client.post(f"/companies/{company_id}/reports/{report_id}/send")

    assert resp.status_code == 502
    assert "email send failed" in resp.json()["detail"].lower()


def test_send_report_renders_a_missing_figure_as_the_literal_string_missing(monkeypatch):
    """_render_report_html's own convention (matching app/stores/
    reports.py's 'missing' convention, code-quality.md: 'a value that
    couldn't be computed shows as missing, never silently as zero'): a
    report figure with no saved reading (value is None) must render as
    the literal word 'missing' in the sent email body, not a blank or a
    fabricated 0."""
    calls = _stub_send_email(monkeypatch)
    company_id = _create_company()
    # "nrr" has never had a reading recorded, so its figure.value is None.
    resp = client.post(
        f"/companies/{company_id}/reports",
        json={"period": "2026-12", "kpis": {"nrr": "Net Revenue Retention"}},
    )
    report_id = resp.json()["id"]
    _approve_report(company_id, report_id, monkeypatch)
    client.put(
        f"/companies/{company_id}/report-recipients",
        json={"emails": ["investor@example.com"]},
    )

    resp = client.post(f"/companies/{company_id}/reports/{report_id}/send")

    assert resp.status_code == 200, resp.text
    assert len(calls) == 1
    assert "Net Revenue Retention: missing" in calls[0]["html_body"]


def test_send_report_is_isolated_per_company():
    """Row-level security: a report id that belongs to a different
    company must 404, never be sendable cross-tenant."""
    company_a = _create_company("Company A")
    company_b = _create_company("Company B")
    report_id = _create_report(company_a)

    resp = client.post(f"/companies/{company_b}/reports/{report_id}/send")
    assert resp.status_code == 404
