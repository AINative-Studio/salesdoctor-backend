"""SD-75: As a founder, I want to approve one version, so that nothing
goes out unseen.

Acceptance criteria under test:
- Approval is recorded with the platform e-signature service, naming
  the version and time.

Plus the definition-of-done's row-level security test: one company's
report approval must never be reachable, nor visible, through another
company's id.

Endpoint:
- POST /companies/{id}/reports/{report_id}/approve

core's document e-signature API (mounted at /api/v1/signatures, Issue
#11740) is the "platform e-signature service" named in the AC -- see
app/connectors/document_signatures.py's module docstring for why that
API, not the ledger review/sign flow this issue's own "Code to reuse"
note names, is the one actually reachable over HTTP today. Every test
here stubs that client's two functions rather than hitting a real
network call.
"""
import uuid

from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.connectors import document_signatures as document_signatures_module
from app.connectors.document_signatures import DocumentSignatureError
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


def _create_report(company_id: str, period: str = "2026-12") -> str:
    resp = client.post(
        f"/companies/{company_id}/reports", json={"period": period, "kpis": {}}
    )
    return resp.json()["id"]


def _stub_signature_service(monkeypatch, *, reference: str = "sig_test_ref_123", signed_at: str = "2026-12-18T10:00:00+00:00"):
    created_calls: list[dict] = []
    signed_calls: list[dict] = []

    async def _fake_create(**kwargs):
        created_calls.append(kwargs)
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
        signed_calls.append(kwargs)
        return {
            "id": str(uuid.uuid4()),
            "signing_reference": kwargs["signing_reference"],
            "status": "signed",
            "typed_full_name": kwargs["typed_full_name"],
            "signed_at": signed_at,
        }

    monkeypatch.setattr(document_signatures_module, "create_signature_request", _fake_create)
    monkeypatch.setattr(document_signatures_module, "sign_request", _fake_sign)
    return created_calls, signed_calls


# --- POST /companies/{id}/reports/{report_id}/approve ---------------------


def test_approve_requires_authentication():
    company_id = _create_company()
    report_id = _create_report(company_id)
    app.dependency_overrides.pop(require_ainative_user, None)

    resp = client.post(
        f"/companies/{company_id}/reports/{report_id}/approve",
        json={"approver_name": "Jane Founder", "approver_email": "jane@example.com"},
    )
    assert resp.status_code == 401


def test_approve_unknown_company_returns_404():
    resp = client.post(
        f"/companies/{uuid.uuid4()}/reports/{uuid.uuid4()}/approve",
        json={"approver_name": "Jane Founder", "approver_email": "jane@example.com"},
    )
    assert resp.status_code == 404


def test_approve_unknown_report_returns_404():
    company_id = _create_company()
    resp = client.post(
        f"/companies/{company_id}/reports/{uuid.uuid4()}/approve",
        json={"approver_name": "Jane Founder", "approver_email": "jane@example.com"},
    )
    assert resp.status_code == 404


def test_approve_records_approval_with_the_platform_e_signature_service(monkeypatch):
    """AC: 'Approval is recorded with the platform e-signature service,
    naming the version and time.'"""
    company_id = _create_company()
    report_id = _create_report(company_id)
    created_calls, signed_calls = _stub_signature_service(monkeypatch)

    resp = client.post(
        f"/companies/{company_id}/reports/{report_id}/approve",
        json={"approver_name": "Jane Founder", "approver_email": "jane@example.com"},
    )

    assert resp.status_code == 200
    body = resp.json()
    assert body["approval"] is not None
    assert body["approval"]["signing_reference"] == "sig_test_ref_123"
    assert body["approval"]["report_id"] == report_id
    assert body["approval"]["approved_by_email"] == "jane@example.com"
    assert body["approval"]["signed_at"] == "2026-12-18T10:00:00+00:00"

    # Exactly one create call and one sign call, naming this exact report
    # version (AC: "naming the version").
    assert len(created_calls) == 1
    assert created_calls[0]["document_version"] == report_id
    assert len(signed_calls) == 1
    assert signed_calls[0]["signing_reference"] == "sig_test_ref_123"


def test_approve_is_not_fabricated_locally_it_calls_the_real_service(monkeypatch):
    """The approval record on the Report must come straight from core's
    e-signature service response, not be computed by this repo."""
    company_id = _create_company()
    report_id = _create_report(company_id)
    _stub_signature_service(
        monkeypatch,
        reference="sig_distinctive_value_xyz",
        signed_at="2030-01-01T00:00:00+00:00",
    )

    resp = client.post(
        f"/companies/{company_id}/reports/{report_id}/approve",
        json={"approver_name": "Jane Founder", "approver_email": "jane@example.com"},
    )

    body = resp.json()
    assert body["approval"]["signing_reference"] == "sig_distinctive_value_xyz"
    assert body["approval"]["signed_at"] == "2030-01-01T00:00:00+00:00"


def test_approve_twice_returns_409_without_recording_a_second_approval(monkeypatch):
    company_id = _create_company()
    report_id = _create_report(company_id)
    _stub_signature_service(monkeypatch, reference="sig_first")

    first = client.post(
        f"/companies/{company_id}/reports/{report_id}/approve",
        json={"approver_name": "Jane Founder", "approver_email": "jane@example.com"},
    )
    assert first.status_code == 200

    created_calls, signed_calls = _stub_signature_service(monkeypatch, reference="sig_second")
    second = client.post(
        f"/companies/{company_id}/reports/{report_id}/approve",
        json={"approver_name": "Someone Else", "approver_email": "else@example.com"},
    )

    assert second.status_code == 409
    # No second signature request was ever created for the already-signed
    # version.
    assert created_calls == []
    assert signed_calls == []

    # The original approval is untouched.
    detail = client.get(f"/companies/{company_id}/reports/{report_id}").json()
    assert detail["approval"]["signing_reference"] == "sig_first"


def test_approve_surfaces_e_signature_service_failure_as_502(monkeypatch):
    async def _failing_create(**kwargs):
        raise DocumentSignatureError("core unreachable")

    monkeypatch.setattr(document_signatures_module, "create_signature_request", _failing_create)

    company_id = _create_company()
    report_id = _create_report(company_id)

    resp = client.post(
        f"/companies/{company_id}/reports/{report_id}/approve",
        json={"approver_name": "Jane Founder", "approver_email": "jane@example.com"},
    )
    assert resp.status_code == 502

    # No approval was recorded locally when the service call failed.
    detail = client.get(f"/companies/{company_id}/reports/{report_id}").json()
    assert detail["approval"] is None


# --- DoD: row-level security test ------------------------------------------


def test_approval_is_isolated_per_company_row_level_security(monkeypatch):
    """DoD: Row-level security test passes.

    Company A's report must never be approvable, nor its approval
    visible, through Company B's id.
    """
    company_a = _create_company("Company A")
    company_b = _create_company("Company B")
    report_a = _create_report(company_a)
    _stub_signature_service(monkeypatch, reference="sig_company_a")

    # Company A's own report approves fine.
    ok = client.post(
        f"/companies/{company_a}/reports/{report_a}/approve",
        json={"approver_name": "Jane Founder", "approver_email": "jane@example.com"},
    )
    assert ok.status_code == 200

    # The same report id is unreachable, and unapprovable, through
    # Company B's id.
    cross_tenant = client.post(
        f"/companies/{company_b}/reports/{report_a}/approve",
        json={"approver_name": "Intruder", "approver_email": "intruder@example.com"},
    )
    assert cross_tenant.status_code == 404

    cross_tenant_get = client.get(f"/companies/{company_b}/reports/{report_a}")
    assert cross_tenant_get.status_code == 404
