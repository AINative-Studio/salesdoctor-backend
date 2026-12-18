"""SD-32: As a CEO, I want to split out outlier enterprise deals, so that
averages are honest.

Acceptance criteria under test:
- A rule moves deals above a set size into their own group.
- The group is shown beside the totals.

Plus the definition-of-done's row-level security test: one company's
enterprise-outlier deals (and its threshold configuration) must never be
visible through another company's id.

Endpoint: GET /companies/{id}/metrics/enterprise-outliers
"""
import uuid

from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.main import app
from app.stores.companies import companies_store
from app.stores.crm_records import crm_records_store, upsert_record
from app.stores.enterprise_outlier_rules import enterprise_outlier_rules_store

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
    enterprise_outlier_rules_store.clear()
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    crm_records_store.clear()
    enterprise_outlier_rules_store.clear()


def _create_company(name: str = "Acme Inc") -> str:
    resp = client.post("/companies", json={"name": name})
    assert resp.status_code == 201
    return resp.json()["id"]


def _add_deal(company_id: str, external_id: str, amount, name: str = "Deal") -> None:
    upsert_record(
        company_id,
        "hubspot",
        "deal",
        external_id,
        {
            "record_type": "deal",
            "external_id": external_id,
            "name": name,
            "stage_id": "closedwon",
            "amount": amount,
        },
    )


def test_deals_above_the_default_threshold_are_split_into_the_outlier_group():
    """AC: 'A rule moves deals above a set size into their own group.'"""
    company_id = _create_company()
    _add_deal(company_id, "deal-1", "5000", name="Small deal")
    _add_deal(company_id, "deal-2", "150000", name="Whale deal")

    resp = client.get(f"/companies/{company_id}/metrics/enterprise-outliers")

    assert resp.status_code == 200
    body = resp.json()
    outlier_ids = {d["external_id"] for d in body["outliers"]}
    standard_ids = {d["external_id"] for d in body["standard"]}
    assert outlier_ids == {"deal-2"}
    assert standard_ids == {"deal-1"}


def test_group_is_shown_beside_the_totals():
    """AC: 'The group is shown beside the totals' — both the outlier
    group's total and the standard group's total are returned together,
    and outliers are excluded from the standard total so averages stay
    honest."""
    company_id = _create_company()
    _add_deal(company_id, "deal-1", "10000")
    _add_deal(company_id, "deal-2", "20000")
    _add_deal(company_id, "deal-3", "200000")

    resp = client.get(f"/companies/{company_id}/metrics/enterprise-outliers")

    body = resp.json()
    assert body["threshold"] == 100000.0
    assert body["standard_total"] == 30000.0
    assert body["outlier_total"] == 200000.0
    assert len(body["standard"]) == 2
    assert len(body["outliers"]) == 1


def test_company_can_set_its_own_threshold():
    company_id = _create_company()
    _add_deal(company_id, "deal-1", "5000")
    _add_deal(company_id, "deal-2", "6000")

    put_resp = client.put(
        f"/companies/{company_id}/metrics/enterprise-outliers/threshold",
        json={"threshold": 5500.0},
    )
    assert put_resp.status_code == 200
    assert put_resp.json()["threshold"] == 5500.0

    resp = client.get(f"/companies/{company_id}/metrics/enterprise-outliers")
    body = resp.json()
    assert {d["external_id"] for d in body["outliers"]} == {"deal-2"}
    assert {d["external_id"] for d in body["standard"]} == {"deal-1"}


def test_deals_with_no_parseable_amount_are_excluded_rather_than_fabricated():
    """code-quality.md: 'A value that couldn't be computed shows as
    missing — never silently as zero.' A deal with a missing/unparseable
    amount can't be bucketed by size at all, so it is left out of both
    groups rather than being guessed into the standard bucket as a fake
    zero-size deal."""
    company_id = _create_company()
    _add_deal(company_id, "deal-1", None)
    _add_deal(company_id, "deal-2", "not-a-number")
    _add_deal(company_id, "deal-3", "5000")

    resp = client.get(f"/companies/{company_id}/metrics/enterprise-outliers")

    body = resp.json()
    all_ids = {d["external_id"] for d in body["outliers"]} | {d["external_id"] for d in body["standard"]}
    assert all_ids == {"deal-3"}
    assert body["excluded_count"] == 2


def test_enterprise_outliers_are_isolated_per_company_row_level_security():
    """DoD: Row-level security test passes.

    Company A's deals and threshold must never be visible, nor editable,
    through Company B's id.
    """
    company_a = _create_company("Company A")
    company_b = _create_company("Company B")

    _add_deal(company_a, "deal-a1", "500000")
    _add_deal(company_b, "deal-b1", "6000")

    client.put(
        f"/companies/{company_a}/metrics/enterprise-outliers/threshold",
        json={"threshold": 1000.0},
    )

    resp_a = client.get(f"/companies/{company_a}/metrics/enterprise-outliers")
    resp_b = client.get(f"/companies/{company_b}/metrics/enterprise-outliers")

    body_a = resp_a.json()
    body_b = resp_b.json()

    # Company A's custom threshold never leaks to company B.
    assert body_a["threshold"] == 1000.0
    assert body_b["threshold"] == 100000.0

    # Company B never sees company A's deals, and vice versa.
    a_ids = {d["external_id"] for d in body_a["outliers"]} | {d["external_id"] for d in body_a["standard"]}
    b_ids = {d["external_id"] for d in body_b["outliers"]} | {d["external_id"] for d in body_b["standard"]}
    assert a_ids == {"deal-a1"}
    assert b_ids == {"deal-b1"}

    resp_wrong_id = client.get(f"/companies/{uuid.uuid4()}/metrics/enterprise-outliers")
    assert resp_wrong_id.status_code == 404
