"""SD-80b: As an owner, I want to choose which parts of my data my
investor sees, so that I control the level of detail shared.

Acceptance criteria (docs/gap-analysis.md's "Proposed splits" section,
SD-80b entry):
- The owner can toggle visibility per report section or data area (e.g.
  hide cash details, show only the scorecard).
- An investor only ever sees the sections currently toggled on,
  re-checked on every read, not just at invite time.

Depends on SD-80a (invite/revoke, already merged) and SD-81 (investor
read access to company numbers, already merged) — this story is the
section-scoping layer on top of both, not a re-do of either.

Endpoint (the 4th SD-80 endpoint SD-80a's docstring explicitly reserved
for this story):
- PATCH /companies/{id}/investors/{investor_id}

Scoping target: SD-81 already proved an investor may read
`GET /companies/{id}/kpis/{kpi}/trend` at all. This story adds the
per-KPI (data-area) visibility check on top of that same read path — a
company member is never affected (owners/members always see every KPI);
only an investor's read is filtered by their current toggles, checked
live on every request via `app.stores.investors.is_section_visible`,
never cached from invite or toggle time.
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

_current_user = OWNER


def _override_verified_user():
    return _current_user


def setup_function():
    global _current_user
    _current_user = OWNER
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


def _create_company(name="Acme Inc"):
    resp = client.post("/companies", json={"name": name})
    assert resp.status_code == 201
    return resp.json()


def _invite_investor(company_id, email=INVESTOR["email"]):
    resp = client.post(f"/companies/{company_id}/investors", json={"email": email})
    assert resp.status_code == 201
    return resp.json()


def test_investor_sees_every_kpi_by_default_no_regression_on_sd_81():
    """Before any toggle is ever set, an invited investor keeps SD-81's
    existing behavior: they can read any KPI. Toggling is opt-in, not a
    silent new default-deny that would break SD-80a/81 investors."""
    global _current_user
    company = _create_company()
    record_reading(company["id"], "mrr", date(2026, 12, 14), 12_000.0)
    record_reading(company["id"], "cash", date(2026, 12, 14), 50_000.0)
    _invite_investor(company["id"])

    _current_user = INVESTOR
    assert client.get(f"/companies/{company['id']}/kpis/mrr/trend").status_code == 200
    assert client.get(f"/companies/{company['id']}/kpis/cash/trend").status_code == 200


def test_owner_can_restrict_investor_to_a_chosen_set_of_sections():
    """AC: 'The owner can toggle visibility per report section or data
    area (e.g. hide cash details, show only the scorecard).'"""
    global _current_user
    company = _create_company()
    record_reading(company["id"], "mrr", date(2026, 12, 14), 12_000.0)
    record_reading(company["id"], "cash", date(2026, 12, 14), 50_000.0)
    investor = _invite_investor(company["id"])

    patch_resp = client.patch(
        f"/companies/{company['id']}/investors/{investor['id']}",
        json={"visible_sections": ["mrr"]},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["visible_sections"] == ["mrr"]

    _current_user = INVESTOR
    assert client.get(f"/companies/{company['id']}/kpis/mrr/trend").status_code == 200
    hidden_resp = client.get(f"/companies/{company['id']}/kpis/cash/trend")
    assert hidden_resp.status_code == 403


def test_toggle_is_re_checked_on_every_read_not_cached_from_toggle_time():
    """AC: 'An investor only ever sees the sections currently toggled on,
    re-checked on every read, not just at invite time.' Widening the
    allowed set must take effect on the very next request."""
    global _current_user
    company = _create_company()
    record_reading(company["id"], "cash", date(2026, 12, 14), 50_000.0)
    investor = _invite_investor(company["id"])

    client.patch(
        f"/companies/{company['id']}/investors/{investor['id']}",
        json={"visible_sections": ["mrr"]},
    )

    _current_user = INVESTOR
    assert client.get(f"/companies/{company['id']}/kpis/cash/trend").status_code == 403

    _current_user = OWNER
    widen_resp = client.patch(
        f"/companies/{company['id']}/investors/{investor['id']}",
        json={"visible_sections": ["mrr", "cash"]},
    )
    assert widen_resp.status_code == 200

    _current_user = INVESTOR
    assert client.get(f"/companies/{company['id']}/kpis/cash/trend").status_code == 200


def test_company_member_is_never_restricted_by_an_investors_toggles():
    """Section toggles scope an investor's view only. A company member
    (including the owner) always keeps full read access regardless of
    what any investor's toggle list says."""
    company = _create_company()
    record_reading(company["id"], "cash", date(2026, 12, 14), 50_000.0)
    investor = _invite_investor(company["id"])

    client.patch(
        f"/companies/{company['id']}/investors/{investor['id']}",
        json={"visible_sections": ["mrr"]},
    )

    resp = client.get(f"/companies/{company['id']}/kpis/cash/trend")
    assert resp.status_code == 200


def test_only_a_company_member_can_set_investor_section_visibility():
    """Fails closed (403) for a non-member, same pattern as invite/revoke
    (_require_company_member)."""
    global _current_user
    company = _create_company()
    investor = _invite_investor(company["id"])

    _current_user = INVESTOR
    resp = client.patch(
        f"/companies/{company['id']}/investors/{investor['id']}",
        json={"visible_sections": ["mrr"]},
    )
    assert resp.status_code == 403


def test_patch_visibility_404s_for_unknown_investor():
    company = _create_company()
    resp = client.patch(
        f"/companies/{company['id']}/investors/does-not-exist",
        json={"visible_sections": ["mrr"]},
    )
    assert resp.status_code == 404


def test_patch_visibility_requires_authentication():
    company = _create_company()
    investor = _invite_investor(company["id"])
    app.dependency_overrides.pop(require_ainative_user, None)

    resp = client.patch(
        f"/companies/{company['id']}/investors/{investor['id']}",
        json={"visible_sections": ["mrr"]},
    )
    assert resp.status_code == 401


def test_investor_section_visibility_is_scoped_to_its_own_company_row_level_security():
    """Row-level security: toggling investor visibility in company A must
    never reach an investor row in company B, even when the same
    investor_id-shaped string is tried against the wrong company."""
    company_a = _create_company("Acme Inc")
    company_b = _create_company("Beta Co")
    investor_a = _invite_investor(company_a["id"])

    resp = client.patch(
        f"/companies/{company_b['id']}/investors/{investor_a['id']}",
        json={"visible_sections": ["mrr"]},
    )
    assert resp.status_code == 404


def test_revoked_investor_still_gets_403_regardless_of_section_toggles():
    """A revoked investor's read stays denied by SD-81's live
    is_active_investor/can_read_company check; section visibility never
    overrides that — it narrows an already-granted read, it does not
    grant one."""
    global _current_user
    company = _create_company()
    record_reading(company["id"], "mrr", date(2026, 12, 14), 12_000.0)
    investor = _invite_investor(company["id"])
    client.patch(
        f"/companies/{company['id']}/investors/{investor['id']}",
        json={"visible_sections": ["mrr"]},
    )

    client.delete(f"/companies/{company['id']}/investors/{investor['id']}")

    _current_user = INVESTOR
    resp = client.get(f"/companies/{company['id']}/kpis/mrr/trend")
    assert resp.status_code == 403


def test_is_section_visible_skips_a_roster_row_for_a_different_email():
    """Direct store-level coverage: is_section_visible loops the whole
    roster looking for the row matching `email`, skipping every row that
    doesn't (the `continue` branch) — exercised here with a second
    investor in the same company's roster whose email isn't the one
    being checked, and whose own restriction must never leak onto the
    first investor's result."""
    from app.stores.investors import investors_store, is_section_visible

    company = _create_company()
    _invite_investor(company["id"], email=INVESTOR["email"])
    _invite_investor(company["id"], email="second-investor@example.com")

    # Toggle a restriction on the second investor's own row only.
    roster = investors_store[company["id"]]
    second_investor_id = next(
        inv_id
        for inv_id, inv in roster.items()
        if inv["email"] == "second-investor@example.com"
    )
    roster[second_investor_id]["visible_sections"] = ["mrr"]

    # Checking the FIRST investor's email must skip over the second
    # investor's row (continue) and fall through to the first investor's
    # own unrestricted (visible_sections=None) row.
    assert is_section_visible(company["id"], INVESTOR["email"], "mrr") is True


def test_is_section_visible_returns_false_when_no_roster_row_matches_the_email():
    """Direct store-level coverage: the function's final `return False`
    when the roster has no row for `email` at all -- reachable in
    practice only by calling the store directly, since the router's own
    access check (can_read_company/is_active_investor) already fails
    closed before this helper is ever consulted for a non-investor."""
    from app.stores.investors import is_section_visible

    company = _create_company()
    _invite_investor(company["id"], email=INVESTOR["email"])

    assert is_section_visible(company["id"], "not-on-the-roster@example.com", "mrr") is False
