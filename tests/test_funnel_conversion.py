"""SD-29a: As a sales leader, I want funnel conversion rates calculated in
code, so that I see where deals stall.

Scope note (see docs/gap-analysis.md, SD-29 row and Proposed splits): the
SD-29 issue bundles three distinct behaviors — stage-conversion rates,
dark-deal detection, and parked/slipped classification — into one 3pt
story. Per .ainative/rules/story-sizing.md ("if a story estimates at 3/5/8,
split before starting"), this change delivers only the first, independently
valuable slice: stage-conversion rates (SD-29a in the gap analysis' draft
split). Dark-deal detection and parked/slipped classification are not
implemented here — see the PR description for why.

Endpoint: GET /companies/{id}/metrics/funnel

Acceptance criteria covered:
- Conversion between stages is calculated in code (no AI call does any
  arithmetic).
- A stage with no deals reaching the previous stage shows its conversion
  as missing (None), never a fabricated or divide-by-zero 0.
"""
from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.main import app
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


def _override_verified_user():
    return OWNER


def setup_function():
    companies_store.clear()
    crm_records_store.clear()
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    crm_records_store.clear()


def _create_company(name="Acme Inc"):
    resp = client.post("/companies", json={"name": name})
    assert resp.status_code == 201
    return resp.json()


def _add_deal(company_id: str, external_id: str, stage_id: str) -> None:
    upsert_record(
        company_id,
        "hubspot",
        "deal",
        external_id,
        {"record_type": "deal", "external_id": external_id, "stage_id": stage_id, "name": "d", "amount": "100"},
    )


def test_funnel_calculates_conversion_between_consecutive_stages():
    """AC: 'Conversion between stages is calculated in code.' Standard
    stage order is new -> qualified -> meeting_scheduled -> ... Conversion
    from stage N to stage N+1 is (count at N+1 or later) / (count at N or
    later) — plain Python division, no model call involved.
    """
    company = _create_company()
    company_id = company["id"]

    # This is a current-stage snapshot count, not a historical funnel: a
    # deal's one raw stage_id places it in exactly one standard stage
    # bucket. 2 deals currently sit at "new" (raw stage with no
    # cleaning-rule mapping, so it stays "new" verbatim); 1 deal currently
    # sits at "qualified" (raw "qualifiedtobuy" maps to "qualified" via
    # the default stage map).
    _add_deal(company_id, "1", "new")
    _add_deal(company_id, "2", "new")
    _add_deal(company_id, "3", "qualifiedtobuy")

    resp = client.get(f"/companies/{company_id}/metrics/funnel")

    assert resp.status_code == 200
    body = resp.json()
    stages = {s["stage"]: s for s in body["stages"]}

    assert stages["new"]["deal_count"] == 2
    assert stages["qualified"]["deal_count"] == 1
    # Conversion INTO "qualified" from "new": 1 / 2 = 0.5
    assert stages["qualified"]["conversion_rate"] == 0.5
    # "new" is the first stage — nothing precedes it, so it has no
    # conversion rate of its own (missing, not a fabricated 1.0 or 0).
    assert stages["new"]["conversion_rate"] is None


def test_funnel_conversion_is_missing_not_zero_when_previous_stage_is_empty():
    """code-quality.md: 'A value that couldn't be computed shows as
    missing — never silently as zero.' A stage with zero deals at the
    preceding stage has nothing to divide by; conversion must be None,
    not a fabricated 0.0.
    """
    company = _create_company()
    company_id = company["id"]

    # Only a "won" deal exists — every earlier stage is empty.
    _add_deal(company_id, "1", "closedwon")

    resp = client.get(f"/companies/{company_id}/metrics/funnel")

    assert resp.status_code == 200
    stages = {s["stage"]: s for s in resp.json()["stages"]}

    assert stages["qualified"]["deal_count"] == 0
    assert stages["qualified"]["conversion_rate"] is None
    assert stages["won"]["deal_count"] == 1
    assert stages["won"]["conversion_rate"] is None


def test_funnel_is_scoped_strictly_by_company_id():
    """Row-level security: company A's deals must never be counted in
    company B's funnel."""
    company_a = _create_company("Company A")
    company_b = _create_company("Company B")

    _add_deal(company_a["id"], "1", "new")
    _add_deal(company_a["id"], "2", "new")
    _add_deal(company_b["id"], "3", "new")

    resp_a = client.get(f"/companies/{company_a['id']}/metrics/funnel")
    resp_b = client.get(f"/companies/{company_b['id']}/metrics/funnel")

    stages_a = {s["stage"]: s for s in resp_a.json()["stages"]}
    stages_b = {s["stage"]: s for s in resp_b.json()["stages"]}

    assert stages_a["new"]["deal_count"] == 2
    assert stages_b["new"]["deal_count"] == 1


def test_funnel_404s_for_unknown_company():
    resp = client.get("/companies/does-not-exist/metrics/funnel")
    assert resp.status_code == 404


def test_funnel_ignores_deal_with_no_stage_id():
    """A deal synced with no stage_id at all (not even an unmapped raw
    id) falls outside every standard stage bucket — it must not crash the
    count and must not be silently attributed to any stage."""
    company = _create_company()
    company_id = company["id"]

    upsert_record(
        company_id,
        "hubspot",
        "deal",
        "1",
        {"record_type": "deal", "external_id": "1", "stage_id": None, "name": "d", "amount": "100"},
    )

    resp = client.get(f"/companies/{company_id}/metrics/funnel")

    assert resp.status_code == 200
    stages = {s["stage"]: s for s in resp.json()["stages"]}
    assert sum(s["deal_count"] for s in stages.values()) == 0
