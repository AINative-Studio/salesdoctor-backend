"""SD-49: As a founder, I want a First Read diagnostic once my tools
connect, so that I see the biggest leaks right away.

Acceptance criteria:
- It runs after the first successful sync.
- It lists the largest findings, such as silent revenue and accounts
  needing cleanup, each with its numbers from code.

Endpoints:
- POST /companies/{id}/first-read   run the diagnostic over already-synced,
                                     already-cleaned data
- GET  /companies/{id}/first-read   show the latest findings

DoD:
- Starts with a failing test (this module's red commit).
- Read-only connectors: N/A here — this reads this service's own already-
  synced crm_records store (SD-13) and cleaning-rules store (SD-14), never
  calls out to an external tool itself.
- No AI arithmetic: every finding number is plain, deterministic Python —
  cleanup counts come straight from app.cleaning.rules.apply_cleaning_rules,
  and the silent-revenue total is a plain sum over parsed deal amounts.
- Row-level security test passes: findings are looked up strictly by
  company_id, proven by a dedicated test (same pattern as
  test_moves.py/test_kpi_trend.py).
"""
from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.diagnostics.first_read import (
    _normalize_stage,
    _parse_amount,
    compute_silent_revenue,
)
from app.main import app
from app.stores.cleaning_rules import cleaning_rules_store
from app.stores.companies import companies_store
from app.stores.crm_records import crm_records_store, upsert_record
from app.stores.first_read import first_read_store
from app.stores.sync_runs import sync_runs_store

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
    cleaning_rules_store.clear()
    sync_runs_store.clear()
    first_read_store.clear()
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    crm_records_store.clear()
    cleaning_rules_store.clear()
    sync_runs_store.clear()
    first_read_store.clear()


def _create_company(name: str = "Acme Inc") -> dict:
    resp = client.post("/companies", json={"name": name})
    assert resp.status_code == 201
    return resp.json()


def _seed_deal(company_id: str, external_id: str, amount, stage: str) -> None:
    upsert_record(
        company_id,
        "hubspot",
        "deals",
        external_id,
        {"id": external_id, "amount": amount, "stage": stage},
    )


class TestParseAmount:
    """Covers app.diagnostics.first_read._parse_amount's missing- and
    unparseable-amount branches: per this module's own docstring, a
    deal whose amount can't be read is excluded from silent revenue
    entirely, never guessed in as a zero -- so these branches must
    return None rather than raise or coerce."""

    def test_a_missing_amount_returns_none(self):
        assert _parse_amount(None) is None

    def test_a_non_numeric_amount_returns_none(self):
        assert _parse_amount("not-a-number") is None


class TestNormalizeStage:
    """Covers app.diagnostics.first_read._normalize_stage's missing-
    stage branch -- a deal with no stage at all must be labeled
    'unknown' (same fallback rule as app.cleaning.rules and
    app.metrics.funnel) rather than left as None or dropped."""

    def test_a_missing_stage_normalizes_to_unknown(self):
        assert _normalize_stage(None, {}) == "unknown"


class TestComputeSilentRevenueSkipsUnreadableDeals:
    def test_a_deal_with_an_unparseable_amount_is_excluded_from_the_total(self):
        """The real correctness risk this guards: without this branch, a
        deal with a malformed amount (e.g. a sync hiccup that leaves
        `amount` as an empty string) could either crash the sum or be
        silently coerced to 0 -- the module's own contract is that it is
        excluded entirely, so a healthy deal's total must come through
        unaffected rather than polluted or zeroed out."""
        deals = [
            {"amount": "50000", "stage": "qualifiedtobuy"},
            {"amount": "not-a-number", "stage": "qualifiedtobuy"},
            {"amount": None, "stage": "qualifiedtobuy"},
        ]

        finding = compute_silent_revenue(deals, {})

        assert finding.value == 50000.0


def test_first_read_404s_for_unknown_company():
    resp = client.post("/companies/does-not-exist/first-read")
    assert resp.status_code == 404


def test_first_read_requires_authentication():
    company = _create_company()
    app.dependency_overrides.pop(require_ainative_user, None)

    resp = client.post(f"/companies/{company['id']}/first-read")

    assert resp.status_code == 401


def test_get_first_read_404s_when_it_has_never_run():
    """AC: 'It runs after the first successful sync.' Before that, there
    is nothing to show yet -- a 404, not a fabricated empty result."""
    company = _create_company()

    resp = client.get(f"/companies/{company['id']}/first-read")

    assert resp.status_code == 404


def test_first_read_lists_silent_revenue_and_accounts_needing_cleanup():
    """AC: 'It lists the largest findings, such as silent revenue and
    accounts needing cleanup, each with its numbers from code.'"""
    company = _create_company()

    # Open pipeline dollars not yet won -- "silent revenue".
    _seed_deal(company["id"], "d1", "50000", "qualifiedtobuy")
    _seed_deal(company["id"], "d2", "25000", "presentationscheduled")
    # A won deal is realized revenue, not silent -- excluded from the total.
    _seed_deal(company["id"], "d3", "10000", "closedwon")

    # A test/sandbox row that SD-14's cleaning rules will strip.
    upsert_record(
        company["id"],
        "hubspot",
        "leads",
        "l1",
        {"id": "l1", "email": "qa+test@example.com"},
    )

    resp = client.post(f"/companies/{company['id']}/first-read")

    assert resp.status_code == 200
    body = resp.json()
    findings_by_type = {f["type"]: f for f in body["findings"]}

    silent_revenue = findings_by_type["silent_revenue"]
    assert silent_revenue["value"] == 75000.0

    cleanup = findings_by_type["accounts_needing_cleanup"]
    assert cleanup["value"] == 1


def test_first_read_findings_are_returned_largest_first():
    company = _create_company()
    _seed_deal(company["id"], "d1", "9999999", "qualifiedtobuy")
    upsert_record(
        company["id"], "hubspot", "leads", "l1", {"id": "l1", "email": "qa+test@example.com"}
    )

    resp = client.post(f"/companies/{company['id']}/first-read")

    values = [f["value"] for f in resp.json()["findings"]]
    assert values == sorted(values, reverse=True)


def test_get_first_read_returns_the_latest_run():
    company = _create_company()
    _seed_deal(company["id"], "d1", "1000", "qualifiedtobuy")
    client.post(f"/companies/{company['id']}/first-read")

    resp = client.get(f"/companies/{company['id']}/first-read")

    assert resp.status_code == 200
    findings_by_type = {f["type"]: f for f in resp.json()["findings"]}
    assert findings_by_type["silent_revenue"]["value"] == 1000.0


def test_get_first_read_requires_authentication():
    company = _create_company()
    client.post(f"/companies/{company['id']}/first-read")
    app.dependency_overrides.pop(require_ainative_user, None)

    resp = client.get(f"/companies/{company['id']}/first-read")

    assert resp.status_code == 401


def test_first_read_is_scoped_to_its_own_company_row_level_security():
    """Row-level security: company A's First Read must never be readable
    through company B's id, even though both share the same process-wide
    store (same pattern as test_moves.py's RLS test)."""
    company_a = _create_company("Acme Inc")
    company_b = _create_company("Beta Co")
    _seed_deal(company_a["id"], "d1", "50000", "qualifiedtobuy")
    client.post(f"/companies/{company_a['id']}/first-read")

    resp = client.get(f"/companies/{company_b['id']}/first-read")

    assert resp.status_code == 404


def test_first_read_rerun_is_scoped_to_its_own_company_data_only():
    """Running First Read for company B must never see company A's deals,
    even though both are stored in the same process-wide crm_records
    store."""
    company_a = _create_company("Acme Inc")
    company_b = _create_company("Beta Co")
    _seed_deal(company_a["id"], "d1", "50000", "qualifiedtobuy")

    resp = client.post(f"/companies/{company_b['id']}/first-read")

    assert resp.status_code == 200
    findings_by_type = {f["type"]: f for f in resp.json()["findings"]}
    assert findings_by_type["silent_revenue"]["value"] == 0.0
