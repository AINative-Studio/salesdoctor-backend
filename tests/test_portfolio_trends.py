"""SD-83: As an investor, I want anonymous trends across companies, so
that I see patterns without names.

Acceptance criteria (issue #90):
- Trends show no company names.
- They use the platform lakehouse service.

"Code to reuse" verification (read directly, not taken on the issue's
word): `core`'s `app/zerodb/lakehouse/scoped_query.py` is a real,
substantial *single-project*-scoped DuckDB engine over raw IoT sensor
Parquet data (ais/radar/sonar/weather/...). It has no concept of
"companies", "KPIs", or cross-tenant aggregation across many projects for
one caller — it exists specifically to confine one project to its own
partition, the opposite operation this story needs (deliberately read
*across* every company that invited this investor). Confirmed: it is not
adaptable here without inventing a cross-tenant aggregation layer that
does not exist in `core` today. This story therefore builds its
anonymization/aggregation layer over this service's own
`kpi_history_store` (already the per-company numbers store, SD-22/81),
not over the lakehouse engine — see this story's PR description for the
full note.

Row-level security note: this is the same *inverted* tenant case SD-80a/
SD-81/SD-82/SD-84 call out — an investor reads **across** company
boundaries by invitation, the opposite of the normal single-tenant
pattern SD-04 tests for. Per code-quality.md ("the isolation test is the
deliverable, not an afterthought"), the RLS/isolation test is written
FIRST and is the primary thing this story proves:
  1. An investor's portfolio trends include ONLY companies that actively
     invited them (test_portfolio_trends_only_includes_invited_companies).
  2. A company that never invited this investor never appears, even when
     other companies did (test_uninvited_company_never_appears... below).
  3. No response field ever carries a company name or company id in any
     recognizable form (test_response_never_leaks_company_identity).
  4. Revoking an investor's access to one company immediately removes
     that company from their portfolio trends (live-checked, not cached
     from invite time — same guarantee as is_active_investor itself).
"""
from datetime import date

from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.main import app
from app.stores.companies import companies_store
from app.stores.investors import investors_store
from app.stores.kpi_history import kpi_history_store, record_reading
from app.stores.members import members_store

client = TestClient(app)

INVESTOR = {
    "status": "READY",
    "email": "paul@investor.example.com",
    "user_id": "33333333-3333-3333-3333-333333333333",
    "project_id": "proj-1",
    "organization_id": "org-1",
    "auth_method": "api_key",
    "tier": "pro",
    "role": "user",
}

OTHER_INVESTOR = {
    "status": "READY",
    "email": "someone-else@investor.example.com",
    "user_id": "55555555-5555-5555-5555-555555555555",
    "project_id": "proj-1",
    "organization_id": "org-1",
    "auth_method": "api_key",
    "tier": "pro",
    "role": "user",
}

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

_current_user = INVESTOR


def _override_verified_user():
    return _current_user


def setup_function():
    global _current_user
    _current_user = INVESTOR
    companies_store.clear()
    members_store.clear()
    investors_store.clear()
    kpi_history_store.clear()
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    members_store.clear()
    investors_store.clear()
    kpi_history_store.clear()


def _create_company(name):
    resp = client.post("/companies", json={"name": name})
    assert resp.status_code == 201
    return resp.json()


def _invite(company_id, email=INVESTOR["email"]):
    resp = client.post(f"/companies/{company_id}/investors", json={"email": email})
    assert resp.status_code == 201
    return resp.json()


def test_portfolio_trends_only_includes_invited_companies():
    """RLS: an investor's portfolio contains exactly the companies that
    actively invited them, no more and no fewer."""
    invited = _create_company("Acme Inc")
    not_invited = _create_company("Beta Co")
    record_reading(invited["id"], "mrr", date(2026, 12, 1), 10_000.0)
    record_reading(invited["id"], "mrr", date(2026, 12, 8), 12_000.0)
    record_reading(not_invited["id"], "mrr", date(2026, 12, 1), 99_000.0)
    _invite(invited["id"])

    resp = client.get("/portfolio/trends")

    assert resp.status_code == 200
    body = resp.json()
    assert len(body["trends"]) == 1
    company_refs = {t["company_ref"] for t in body["trends"]}
    assert len(company_refs) == 1


def test_uninvited_company_never_appears_even_when_other_companies_invited():
    """Same RLS guarantee with more than one real company in the system,
    to rule out an accidental 'return everything' implementation."""
    invited_a = _create_company("Acme Inc")
    invited_b = _create_company("Gamma LLC")
    not_invited = _create_company("Beta Co")
    for company in (invited_a, invited_b, not_invited):
        record_reading(company["id"], "mrr", date(2026, 12, 1), 50_000.0)
    _invite(invited_a["id"])
    _invite(invited_b["id"])

    resp = client.get("/portfolio/trends")

    assert resp.status_code == 200
    body = resp.json()
    assert len(body["trends"]) == 2


def test_response_never_leaks_company_identity():
    """AC: 'Trends show no company names.' No field anywhere in the
    response may carry the real company name or its real company id —
    not just a missing 'name' key, but no recognizable identifier at
    all."""
    company = _create_company("Should Never Appear Inc")
    record_reading(company["id"], "mrr", date(2026, 12, 1), 10_000.0)
    _invite(company["id"])

    resp = client.get("/portfolio/trends")

    assert resp.status_code == 200
    raw_text = resp.text
    assert "Should Never Appear" not in raw_text
    assert company["id"] not in raw_text
    for trend in resp.json()["trends"]:
        assert "company_id" not in trend
        assert "name" not in trend
        assert "company_name" not in trend


def test_revoked_investor_immediately_loses_company_from_portfolio():
    """Live-checked on every request, not cached from invite time — same
    guarantee as is_active_investor/can_read_company."""
    global _current_user
    _current_user = OWNER
    company = _create_company("Acme Inc")
    record_reading(company["id"], "mrr", date(2026, 12, 1), 10_000.0)
    investor = _invite(company["id"])

    _current_user = INVESTOR
    resp = client.get("/portfolio/trends")
    assert len(resp.json()["trends"]) == 1

    _current_user = OWNER
    revoke_resp = client.delete(
        f"/companies/{company['id']}/investors/{investor['id']}"
    )
    assert revoke_resp.status_code == 204

    _current_user = INVESTOR
    resp = client.get("/portfolio/trends")
    assert resp.json()["trends"] == []


def test_two_investors_see_disjoint_portfolios():
    """A second investor invited to a different company never sees the
    first investor's companies, and vice versa — cross-investor
    isolation, not just cross-company."""
    global _current_user
    company_a = _create_company("Acme Inc")
    company_b = _create_company("Beta Co")
    record_reading(company_a["id"], "mrr", date(2026, 12, 1), 10_000.0)
    record_reading(company_b["id"], "mrr", date(2026, 12, 1), 20_000.0)
    _invite(company_a["id"], email=INVESTOR["email"])
    _invite(company_b["id"], email=OTHER_INVESTOR["email"])

    resp = client.get("/portfolio/trends")
    assert len(resp.json()["trends"]) == 1

    _current_user = OTHER_INVESTOR
    resp2 = client.get("/portfolio/trends")
    assert len(resp2.json()["trends"]) == 1

    assert resp.json()["trends"][0]["company_ref"] != resp2.json()["trends"][0]["company_ref"]


def test_non_investor_sees_empty_portfolio_not_an_error():
    """A signed-in user who is not an investor anywhere has a valid, empty
    portfolio — not a 403/404. Absence of access is a valid empty state
    (same code-quality principle test_kpi_history applies to missing
    readings)."""
    _create_company("Acme Inc")

    resp = client.get("/portfolio/trends")

    assert resp.status_code == 200
    assert resp.json()["trends"] == []


def test_portfolio_trends_requires_authentication():
    app.dependency_overrides.pop(require_ainative_user, None)

    resp = client.get("/portfolio/trends")

    assert resp.status_code == 401


def test_invited_company_with_no_mrr_readings_at_all_is_excluded_from_the_portfolio():
    """A company that actively invited this investor but has never had
    an MRR reading recorded has nothing to show a trend for -- it is
    skipped from the portfolio entirely, not included with an empty or
    fabricated series."""
    company = _create_company("Acme Inc")
    _invite(company["id"])

    resp = client.get("/portfolio/trends")

    assert resp.status_code == 200
    assert resp.json()["trends"] == []


def test_company_with_fewer_than_two_readings_has_no_fabricated_comparison():
    """code-quality.md: a value that couldn't be computed shows as
    missing, never silently as zero."""
    company = _create_company("Acme Inc")
    record_reading(company["id"], "mrr", date(2026, 12, 1), 10_000.0)
    _invite(company["id"])

    resp = client.get("/portfolio/trends")

    trend = resp.json()["trends"][0]
    assert trend["comparison"] is None
