"""SD-28: As a sales leader, I want speed to lead against business-hours
SLAs, so that untouched inbound leads stand out.

Endpoint: GET /companies/{id}/metrics/speed-to-lead

Acceptance criteria covered:
- The metric uses the company's business hours.
- Each late lead is counted.
- No AI call does any arithmetic.

Decision made by Toby (not Paul), flagged for override if wrong: no
connector stores a real lead-creation or first-response timestamp yet, so
this endpoint reads crm_records' own `_first_synced_at` as a proxy for
"lead created", and the earliest synced "note"/"activity" row for that
lead as a proxy for "first response" — a lead with none of the latter
reports as "missing". See app/routers/speed_to_lead.py's module docstring
for the full reasoning.

Plus the definition-of-done's row-level security test: one company's
leads must never be counted in another company's speed-to-lead metric.
"""
import uuid
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.main import app
from app.stores.business_hours import business_hours_store
from app.stores.companies import companies_store
from app.stores.crm_records import crm_records_store, upsert_record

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

OTHER_USER = {
    "status": "READY",
    "email": "other@example.com",
    "user_id": "22222222-2222-2222-2222-222222222222",
    "project_id": "proj-1",
    "organization_id": "org-1",
    "auth_method": "api_key",
    "tier": "pro",
    "role": "user",
}

_current_user = OWNER


def _override_verified_user():
    return _current_user


def setup_function():
    global _current_user
    _current_user = OWNER
    companies_store.clear()
    crm_records_store.clear()
    business_hours_store.clear()
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    crm_records_store.clear()
    business_hours_store.clear()


def _create_company(name: str = "Acme Inc") -> str:
    resp = client.post("/companies", json={"name": name})
    return resp.json()["id"]


def _seed_lead(company_id: str, external_id: str, first_synced_at: datetime) -> None:
    upsert_record(company_id, "hubspot", "lead", external_id, {"record_type": "lead", "external_id": external_id})
    crm_records_store[(company_id, "hubspot", "lead", external_id)]["_first_synced_at"] = (
        first_synced_at.isoformat()
    )


def _seed_activity(company_id: str, external_id: str, lead_id: str, first_synced_at: datetime) -> None:
    upsert_record(
        company_id,
        "hubspot",
        "note",
        external_id,
        {"record_type": "note", "external_id": external_id, "lead_id": lead_id},
    )
    crm_records_store[(company_id, "hubspot", "note", external_id)]["_first_synced_at"] = (
        first_synced_at.isoformat()
    )


def test_speed_to_lead_requires_authentication():
    company_id = _create_company()
    app.dependency_overrides.pop(require_ainative_user, None)
    resp = client.get(f"/companies/{company_id}/metrics/speed-to-lead")
    assert resp.status_code == 401


def test_speed_to_lead_unknown_company_returns_404():
    resp = client.get(f"/companies/{uuid.uuid4()}/metrics/speed-to-lead")
    assert resp.status_code == 404


def test_lead_with_no_synced_activity_reports_missing_not_late_or_on_time():
    company_id = _create_company()
    _seed_lead(company_id, "lead-1", datetime.now(timezone.utc) - timedelta(hours=5))

    resp = client.get(f"/companies/{company_id}/metrics/speed-to-lead")
    assert resp.status_code == 200
    body = resp.json()

    assert len(body["leads"]) == 1
    assert body["leads"][0]["response_status"] == "missing"
    assert body["leads"][0]["first_response_at"] is None
    assert body["missing_count"] == 1
    assert body["late_count"] == 0
    assert body["on_time_count"] == 0


def test_late_lead_is_counted_using_synced_activity_as_first_response():
    company_id = _create_company()
    created_at = datetime(2026, 1, 5, 10, 0, tzinfo=timezone.utc)  # Monday
    _seed_lead(company_id, "lead-1", created_at)
    _seed_activity(company_id, "note-1", "lead-1", created_at + timedelta(hours=4))

    resp = client.get(f"/companies/{company_id}/metrics/speed-to-lead")
    body = resp.json()

    assert body["leads"][0]["response_status"] == "late"
    assert body["late_count"] == 1


def test_metric_uses_the_companys_own_business_hours():
    company_id = _create_company()
    client.put(
        f"/companies/{company_id}/business-hours",
        json={"timezone": "America/New_York", "work_days": [0, 1, 2, 3, 4], "start_hour": 9, "end_hour": 17},
    )

    # Monday 8am ET (13:00 UTC, before business hours open) -> responded
    # Monday 10am ET (15:00 UTC): only 1 business hour elapsed.
    created_at = datetime(2026, 1, 5, 13, 0, tzinfo=timezone.utc)
    _seed_lead(company_id, "lead-1", created_at)
    _seed_activity(company_id, "note-1", "lead-1", created_at + timedelta(hours=2))

    resp = client.get(f"/companies/{company_id}/metrics/speed-to-lead")
    body = resp.json()

    assert body["leads"][0]["business_hours_to_respond"] == 1.0
    assert body["leads"][0]["response_status"] == "on_time"


def test_lead_row_with_no_first_synced_at_is_skipped_defensively():
    """Defensive guard: a lead row somehow missing _first_synced_at (not
    producible by the current crm_records.upsert_record, which always
    stamps it on first insert -- but this endpoint does not assume that
    invariant holds forever) has nothing to measure speed-to-lead
    against, so it is skipped rather than crashing or being counted with
    a fabricated timestamp."""
    company_id = _create_company()
    upsert_record(
        company_id, "hubspot", "lead", "lead-broken",
        {"record_type": "lead", "external_id": "lead-broken"},
    )
    # Simulate a row with no _first_synced_at stamp at all.
    del crm_records_store[(company_id, "hubspot", "lead", "lead-broken")]["_first_synced_at"]

    resp = client.get(f"/companies/{company_id}/metrics/speed-to-lead")

    assert resp.status_code == 200
    assert resp.json()["leads"] == []


def test_activity_row_with_no_lead_id_or_first_synced_at_is_skipped_defensively():
    """Same defensive guard on the activity/first-response side: a note
    or activity row missing lead_id, or missing _first_synced_at, cannot
    be attributed to any lead's first-response time, so it must never be
    counted as that lead's response -- the lead still reports 'missing'
    rather than a wrong or fabricated response time."""
    company_id = _create_company()
    created_at = datetime(2026, 1, 5, 10, 0, tzinfo=timezone.utc)
    _seed_lead(company_id, "lead-1", created_at)

    # An activity row with no lead_id at all.
    upsert_record(
        company_id, "hubspot", "note", "note-no-lead-id",
        {"record_type": "note", "external_id": "note-no-lead-id"},
    )

    # An activity row that does name lead-1 but has no _first_synced_at.
    upsert_record(
        company_id, "hubspot", "activity", "activity-no-timestamp",
        {"record_type": "activity", "external_id": "activity-no-timestamp", "lead_id": "lead-1"},
    )
    del crm_records_store[(company_id, "hubspot", "activity", "activity-no-timestamp")]["_first_synced_at"]

    resp = client.get(f"/companies/{company_id}/metrics/speed-to-lead")
    body = resp.json()

    assert body["leads"][0]["response_status"] == "missing"
    assert body["missing_count"] == 1


def test_speed_to_lead_is_scoped_strictly_by_company_id_row_level_security():
    """A company A lead counted as late must never show up in company
    B's speed-to-lead metric, and vice versa — the row-level isolation
    this story's DoD requires."""
    global _current_user
    company_a = _create_company("Acme Inc")
    created_at = datetime(2026, 1, 5, 10, 0, tzinfo=timezone.utc)
    _seed_lead(company_a, "lead-a", created_at)
    _seed_activity(company_a, "note-a", "lead-a", created_at + timedelta(hours=5))

    _current_user = OTHER_USER
    company_b = _create_company("Beta Co")
    _seed_lead(company_b, "lead-b", created_at)
    _seed_activity(company_b, "note-b", "lead-b", created_at + timedelta(minutes=5))
    _current_user = OWNER

    resp_a = client.get(f"/companies/{company_a}/metrics/speed-to-lead")
    resp_b = client.get(f"/companies/{company_b}/metrics/speed-to-lead")

    assert len(resp_a.json()["leads"]) == 1
    assert resp_a.json()["leads"][0]["external_id"] == "lead-a"
    assert resp_a.json()["late_count"] == 1

    assert len(resp_b.json()["leads"]) == 1
    assert resp_b.json()["leads"][0]["external_id"] == "lead-b"
    assert resp_b.json()["on_time_count"] == 1
