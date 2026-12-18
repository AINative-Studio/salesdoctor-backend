"""SD-28: As a sales leader, I want speed to lead against business-hours
SLAs, so that untouched inbound leads stand out.

Endpoint: GET /companies/{id}/metrics/speed-to-lead

Decision made by Toby (not Paul), flagged for override if wrong: no
connector synced so far stores a real CRM-side lead-creation or
first-response timestamp, so this endpoint reads two sync-side proxies
from this service's own crm_records store instead of true CRM
timestamps — see app/metrics/speed_to_lead.py's module docstring for the
full reasoning, and this story's PR description for the callout required
by .ainative/rules/git-and-pr.md.

- "Lead created" = a lead row's own `_first_synced_at` (stamped by
  app/stores/crm_records.py on first sync, never rewritten on resync).
- "First response" = the earliest `_first_synced_at` among any row this
  service has synced with record_type "note" or "activity" whose
  `lead_id` field names that lead's external_id. No connector landed so
  far produces that record_type, so in practice every lead's response
  status resolves to "missing" today — this endpoint is wired to use real
  activity data the moment a connector starts syncing it, with no further
  change needed here.

DoD:
- Read-only connectors: N/A — this endpoint reads this service's own
  crm_records store, it does not call out to any external tool itself.
- No AI arithmetic: app.metrics.speed_to_lead.calculate_speed_to_lead is
  plain, deterministic datetime/zoneinfo math.
- Row-level security test passes: leads are looked up strictly by
  company_id (same pattern as app/routers/metrics_funnel.py), proven by
  tests/test_speed_to_lead_endpoint.py's
  test_speed_to_lead_is_scoped_strictly_by_company_id.
"""
from datetime import datetime
from typing import Dict

from fastapi import APIRouter, Depends, HTTPException, status

from app.auth.ainative_auth import require_ainative_user
from app.metrics.speed_to_lead import SpeedToLeadResult, calculate_speed_to_lead
from app.stores.business_hours import get_business_hours
from app.stores.companies import companies_store
from app.stores.crm_records import records_for_company

router = APIRouter()

#: Record types treated as a lead's "first response" signal, once a
#: connector starts syncing them. Not produced by any connector today —
#: see this module's docstring.
_ACTIVITY_RECORD_TYPES = ("note", "activity")


def _require_company(company_id: str) -> None:
    if company_id not in companies_store:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")


def _parse_timestamp(raw: str) -> datetime:
    return datetime.fromisoformat(raw)


@router.get(
    "/companies/{company_id}/metrics/speed-to-lead",
    response_model=SpeedToLeadResult,
)
async def get_speed_to_lead(
    company_id: str,
    user: dict = Depends(require_ainative_user),
) -> SpeedToLeadResult:
    """Speed-to-lead outcomes for one company, scoped strictly by
    company_id — one company's leads are never counted in another
    company's speed-to-lead metric (row-level isolation).
    """
    _require_company(company_id)

    company_rows = records_for_company(company_id)

    leads = []
    for row in company_rows:
        if row.get("record_type") != "lead":
            continue
        first_synced_at = row.get("_first_synced_at")
        if first_synced_at is None:
            # Can't happen for a row written by the current
            # crm_records.upsert_record, but a lead with no sync
            # timestamp has nothing to measure speed-to-lead against.
            continue
        leads.append(
            {
                "external_id": row["external_id"],
                "created_at": _parse_timestamp(first_synced_at),
            }
        )

    first_activity_at_by_lead_id: Dict[str, datetime] = {}
    for row in company_rows:
        if row.get("record_type") not in _ACTIVITY_RECORD_TYPES:
            continue
        lead_id = row.get("lead_id")
        first_synced_at = row.get("_first_synced_at")
        if lead_id is None or first_synced_at is None:
            continue
        activity_at = _parse_timestamp(first_synced_at)
        existing = first_activity_at_by_lead_id.get(lead_id)
        if existing is None or activity_at < existing:
            first_activity_at_by_lead_id[lead_id] = activity_at

    hours_config = get_business_hours(company_id)

    return calculate_speed_to_lead(leads, first_activity_at_by_lead_id, hours_config)
