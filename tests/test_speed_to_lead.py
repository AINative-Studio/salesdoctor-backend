"""SD-28: As a sales leader, I want speed to lead against business-hours
SLAs, so that untouched inbound leads stand out.

Acceptance criteria covered:
- The metric uses the company's business hours.
- Each late lead is counted.
- No AI call does any arithmetic.

Decision made by Toby (not Paul), flagged for override if wrong: no
connector stores a real lead-creation or first-response timestamp yet, so
this story uses sync-side proxies — a lead's `_first_synced_at` in this
service's own crm_records store stands in for "lead created", and the
earliest synced activity/note row for that lead stands in for "first
response". A lead with no synced activity data reports as "missing", not
"late" or "on time". See app/metrics/speed_to_lead.py's module docstring
and this story's PR description for the full reasoning.

This file covers the pure calculation engine (app.metrics.speed_to_lead).
tests/test_speed_to_lead_endpoint.py covers the HTTP endpoint, business
hours config endpoints, and row-level security.
"""
from datetime import datetime, timedelta, timezone

from app.metrics.speed_to_lead import _business_hours_elapsed, calculate_speed_to_lead
from app.stores.business_hours import BusinessHours

UTC_9_TO_5_MON_FRI = BusinessHours(
    timezone="UTC", work_days=[0, 1, 2, 3, 4], start_hour=9, end_hour=17
)


def _lead(external_id: str, created_at: datetime) -> dict:
    return {"external_id": external_id, "created_at": created_at}


def test_lead_responded_to_within_one_business_hour_is_on_time():
    created_at = datetime(2026, 1, 5, 10, 0, tzinfo=timezone.utc)  # Monday 10am UTC
    responded_at = created_at + timedelta(minutes=30)

    result = calculate_speed_to_lead(
        [_lead("lead-1", created_at)],
        {"lead-1": responded_at},
        UTC_9_TO_5_MON_FRI,
    )

    assert result.leads[0].response_status == "on_time"
    assert result.on_time_count == 1
    assert result.late_count == 0
    assert result.missing_count == 0


def test_lead_responded_to_after_one_business_hour_is_late():
    created_at = datetime(2026, 1, 5, 10, 0, tzinfo=timezone.utc)  # Monday 10am UTC
    responded_at = created_at + timedelta(hours=3)

    result = calculate_speed_to_lead(
        [_lead("lead-1", created_at)],
        {"lead-1": responded_at},
        UTC_9_TO_5_MON_FRI,
    )

    assert result.leads[0].response_status == "late"
    assert result.leads[0].business_hours_to_respond == 3.0
    assert result.late_count == 1
    assert result.on_time_count == 0


def test_lead_with_no_synced_activity_is_missing_not_late_or_on_time():
    created_at = datetime(2026, 1, 5, 10, 0, tzinfo=timezone.utc)

    result = calculate_speed_to_lead(
        [_lead("lead-1", created_at)],
        {},  # no activity synced for this lead at all
        UTC_9_TO_5_MON_FRI,
    )

    lead = result.leads[0]
    assert lead.response_status == "missing"
    assert lead.first_response_at is None
    assert lead.business_hours_to_respond is None
    assert result.missing_count == 1
    assert result.late_count == 0
    assert result.on_time_count == 0


def test_weekend_and_overnight_hours_do_not_count_toward_response_time():
    # Friday 4:30pm UTC -> responded Monday 9:30am UTC. Only the last 30
    # minutes of Friday, plus the first 30 minutes of Monday, fall inside
    # business hours: 1.0 business hour total, not ~65 wall-clock hours.
    created_at = datetime(2026, 1, 2, 16, 30, tzinfo=timezone.utc)  # Friday
    responded_at = datetime(2026, 1, 5, 9, 30, tzinfo=timezone.utc)  # Monday

    result = calculate_speed_to_lead(
        [_lead("lead-1", created_at)],
        {"lead-1": responded_at},
        UTC_9_TO_5_MON_FRI,
    )

    lead = result.leads[0]
    assert lead.business_hours_to_respond == 1.0
    assert lead.response_status == "on_time"


def test_business_hours_respect_each_companys_own_timezone():
    # 9am-5pm America/New_York is 14:00-22:00 UTC during EST (no DST in
    # January). A lead created at 13:00 UTC (8am ET, before business
    # hours open) responded to at 15:00 UTC (10am ET) has only 1 business
    # hour elapsed (14:00-15:00 UTC), not 2 wall-clock hours.
    ny_hours = BusinessHours(
        timezone="America/New_York", work_days=[0, 1, 2, 3, 4], start_hour=9, end_hour=17
    )
    created_at = datetime(2026, 1, 5, 13, 0, tzinfo=timezone.utc)  # Monday 8am ET
    responded_at = datetime(2026, 1, 5, 15, 0, tzinfo=timezone.utc)  # Monday 10am ET

    result = calculate_speed_to_lead(
        [_lead("lead-1", created_at)], {"lead-1": responded_at}, ny_hours
    )

    assert result.leads[0].business_hours_to_respond == 1.0
    assert result.leads[0].response_status == "on_time"


def test_each_late_lead_is_counted_across_multiple_leads():
    created_at = datetime(2026, 1, 5, 10, 0, tzinfo=timezone.utc)
    on_time_lead = _lead("lead-on-time", created_at)
    late_lead = _lead("lead-late", created_at)
    missing_lead = _lead("lead-missing", created_at)

    result = calculate_speed_to_lead(
        [on_time_lead, late_lead, missing_lead],
        {
            "lead-on-time": created_at + timedelta(minutes=10),
            "lead-late": created_at + timedelta(hours=5),
        },
        UTC_9_TO_5_MON_FRI,
    )

    assert result.on_time_count == 1
    assert result.late_count == 1
    assert result.missing_count == 1


def test_business_hours_elapsed_is_zero_when_end_is_not_after_start():
    """_business_hours_elapsed's own early-return guard: a response that
    is at or before its own creation time (clock skew between synced
    rows, or the exact same instant) has zero elapsed business time, not
    a negative or nonsensical duration."""
    created_at = datetime(2026, 1, 5, 10, 0, tzinfo=timezone.utc)  # Monday

    same_instant = _business_hours_elapsed(created_at, created_at, UTC_9_TO_5_MON_FRI)
    before = _business_hours_elapsed(
        created_at, created_at - timedelta(hours=1), UTC_9_TO_5_MON_FRI
    )

    assert same_instant == 0.0
    assert before == 0.0
