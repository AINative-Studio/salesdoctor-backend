"""SD-37: As a user, I want alerts to resolve on their own, so that the
list stays honest.

Acceptance criteria:
- An alert closes when its KPI returns to green.
- A person can also acknowledge or resolve it.

Endpoint: PATCH /companies/{id}/alerts/{alert_id}

Scope note (see this story's PR body for the full explanation): the
auto-resolve-on-green half of the AC depends on SD-36's rule content
(which KPI/threshold each alert watches, and what "green" means for it) —
still blocked per SD-36's own issue comment. This story ships the half
that is not content-blocked: the shared `status` field on an Alert
(open/acknowledged/resolved) and the manual PATCH a person uses to
acknowledge or resolve one. Once SD-36 lands real rule/threshold content,
wiring "KPI back to green" to call `resolve_alert` is that story's
follow-up, not a new mechanism here.

"Code to reuse" on the SD-37 issue: "None found. Build new." — confirmed;
this only extends the existing app/stores/alerts.py (SD-39) Alert model
and router with a status field and one PATCH handler, following the same
shape as app/routers/moves.py's SD-34 PATCH (toggle a field on a shared
record, company-scoped, 404 on an unknown id).

DoD:
- Starts with a failing test (this file's red commit).
- Read-only connectors: N/A — this only ever touches this service's own
  alert store, never an external connector.
- No AI arithmetic: status is a plain, explicit string set by the caller;
  nothing here is computed or inferred by a model.
- Row-level security test passes: an alert can only be read or patched
  through the company_id it actually belongs to (same pattern as
  test_moves.py's and test_alerts_stream.py's row-level-security tests).
"""
from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.main import app
from app.stores.alerts import (
    alerts_for_company,
    alerts_store,
    publish_alert,
    set_alert_status,
    subscribe,
    unsubscribe,
)
from app.stores.companies import companies_store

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
    alerts_store.clear()
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    alerts_store.clear()


def _create_company(name="Acme Inc"):
    resp = client.post("/companies", json={"name": name})
    assert resp.status_code == 201
    return resp.json()


def test_new_alert_defaults_to_open_status():
    company = _create_company()

    alert = publish_alert(company["id"], "Deal gone dark", severity="warning")

    assert alert.status == "open"


def test_a_person_can_acknowledge_an_alert():
    company = _create_company()
    alert = publish_alert(company["id"], "Deal gone dark", severity="warning")

    resp = client.patch(
        f"/companies/{company['id']}/alerts/{alert.id}",
        json={"status": "acknowledged"},
    )

    assert resp.status_code == 200
    assert resp.json()["status"] == "acknowledged"


def test_a_person_can_resolve_an_alert():
    company = _create_company()
    alert = publish_alert(company["id"], "Deal gone dark", severity="warning")

    resp = client.patch(
        f"/companies/{company['id']}/alerts/{alert.id}",
        json={"status": "resolved"},
    )

    assert resp.status_code == 200
    assert resp.json()["status"] == "resolved"


def test_alerts_for_company_returns_every_published_alert_oldest_first():
    """Direct store-level coverage: alerts_for_company is not called by
    any router today, but is a real exported part of this store's API —
    every alert published for a company, oldest first, scoped strictly
    by company_id."""
    company_a = _create_company("Company A")
    company_b = _create_company("Company B")
    first = publish_alert(company_a["id"], "First alert")
    second = publish_alert(company_a["id"], "Second alert")
    publish_alert(company_b["id"], "Company B's own alert")

    result = alerts_for_company(company_a["id"])

    assert [a.id for a in result] == [first.id, second.id]


def test_alerts_for_company_returns_empty_list_for_a_company_with_no_alerts():
    company = _create_company()

    assert alerts_for_company(company["id"]) == []


def test_set_alert_status_returns_none_for_an_unknown_alert():
    """Direct store-level coverage: set_alert_status's own not-found
    branch. The HTTP router 404s before ever reaching this, since it
    checks get_alert first -- so this guard is only exercised by calling
    the store function directly, same as any other defensive store-level
    check."""
    company = _create_company()

    result = set_alert_status(company["id"], "does-not-exist", "resolved")

    assert result is None


def test_unsubscribe_is_a_safe_no_op_for_an_already_removed_queue():
    """Direct store-level coverage: unsubscribe's own docstring guarantee
    ('Safe to call even if it's already gone') -- calling it twice for
    the same queue, or for a company with no subscribers at all, must
    never raise."""
    company = _create_company()
    queue = subscribe(company["id"])

    unsubscribe(company["id"], queue)
    # Second call for the same (now-removed) queue: still a no-op.
    unsubscribe(company["id"], queue)
    # A company that never had any subscriber at all: also a no-op.
    unsubscribe("some-other-company-with-no-subscribers", queue)


def test_patch_rejects_an_unknown_status_value():
    company = _create_company()
    alert = publish_alert(company["id"], "Deal gone dark", severity="warning")

    resp = client.patch(
        f"/companies/{company['id']}/alerts/{alert.id}",
        json={"status": "not-a-real-status"},
    )

    assert resp.status_code == 422


def test_patch_404s_for_unknown_alert():
    company = _create_company()

    resp = client.patch(
        f"/companies/{company['id']}/alerts/does-not-exist",
        json={"status": "resolved"},
    )

    assert resp.status_code == 404


def test_patch_404s_for_unknown_company():
    resp = client.patch(
        "/companies/does-not-exist/alerts/does-not-exist",
        json={"status": "resolved"},
    )

    assert resp.status_code == 404


def test_patch_requires_authentication():
    company = _create_company()
    alert = publish_alert(company["id"], "Deal gone dark", severity="warning")
    app.dependency_overrides.pop(require_ainative_user, None)

    resp = client.patch(
        f"/companies/{company['id']}/alerts/{alert.id}",
        json={"status": "resolved"},
    )

    assert resp.status_code == 401


def test_resolving_an_alert_is_scoped_to_its_own_company_row_level_security():
    """An alert belonging to company A must never be reachable or
    patchable through company B's id, even though both share the same
    process-wide store (same pattern as test_moves.py's and
    test_alerts_stream.py's row-level-security tests)."""
    company_a = _create_company("Acme Inc")
    company_b = _create_company("Beta Co")
    alert = publish_alert(company_a["id"], "Acme-only alert", severity="warning")

    resp = client.patch(
        f"/companies/{company_b['id']}/alerts/{alert.id}",
        json={"status": "resolved"},
    )

    assert resp.status_code == 404
    # And it is untouched when read back through its real company.
    assert alerts_store[company_a["id"]][0].status == "open"
