"""SD-14: As a company, I want HubSpot data cleaned by my rules, so that
test and internal rows don't skew the numbers.

Acceptance criteria under test:
- Test, sandbox and internal rows are stripped by rule.
- Non-standard stage IDs are normalized to a standard set.
- Each rule shows how many rows it removed.

Plus the definition-of-done's row-level security test: one company's
cleaning-rule configuration (and the counts produced by applying it) must
never be visible through another company's id.
"""
import uuid

from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.main import app
from app.stores.cleaning_rules import cleaning_rules_store
from app.stores.companies import companies_store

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
    cleaning_rules_store.clear()
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    cleaning_rules_store.clear()


def _create_company(name: str = "Acme Inc") -> str:
    resp = client.post("/companies", json={"name": name})
    return resp.json()["id"]


# --- GET /companies/{id}/cleaning-rules --------------------------------


def test_get_cleaning_rules_requires_authentication():
    company_id = _create_company()
    app.dependency_overrides.pop(require_ainative_user, None)
    resp = client.get(f"/companies/{company_id}/cleaning-rules")
    assert resp.status_code == 401


def test_get_cleaning_rules_unknown_company_returns_404():
    resp = client.get(f"/companies/{uuid.uuid4()}/cleaning-rules")
    assert resp.status_code == 404


def test_get_cleaning_rules_returns_sensible_defaults_for_a_new_company():
    company_id = _create_company()
    resp = client.get(f"/companies/{company_id}/cleaning-rules")
    assert resp.status_code == 200
    body = resp.json()

    strip_rule = next(r for r in body["strip_rules"] if r["id"] == "strip_test_rows")
    assert strip_rule["enabled"] is True
    sandbox_rule = next(r for r in body["strip_rules"] if r["id"] == "strip_sandbox_rows")
    assert sandbox_rule["enabled"] is True
    internal_rule = next(r for r in body["strip_rules"] if r["id"] == "strip_internal_rows")
    assert internal_rule["enabled"] is True

    assert "stage_map" in body
    assert isinstance(body["stage_map"], dict)
    assert len(body["stage_map"]) > 0


# --- PUT /companies/{id}/cleaning-rules --------------------------------


def test_put_cleaning_rules_requires_authentication():
    company_id = _create_company()
    app.dependency_overrides.pop(require_ainative_user, None)
    resp = client.put(f"/companies/{company_id}/cleaning-rules", json={"strip_rules": [], "stage_map": {}})
    assert resp.status_code == 401


def test_put_cleaning_rules_unknown_company_returns_404():
    resp = client.put(
        f"/companies/{uuid.uuid4()}/cleaning-rules",
        json={"strip_rules": [], "stage_map": {}},
    )
    assert resp.status_code == 404


def test_put_cleaning_rules_saves_company_specific_config():
    company_id = _create_company()
    body = {
        "strip_rules": [
            {"id": "strip_test_rows", "enabled": True},
            {"id": "strip_sandbox_rows", "enabled": False},
            {"id": "strip_internal_rows", "enabled": True},
        ],
        "stage_map": {"qualifiedtobuy": "qualified", "closedwon": "won"},
    }
    resp = client.put(f"/companies/{company_id}/cleaning-rules", json=body)
    assert resp.status_code == 200

    saved = client.get(f"/companies/{company_id}/cleaning-rules").json()
    sandbox_rule = next(r for r in saved["strip_rules"] if r["id"] == "strip_sandbox_rows")
    assert sandbox_rule["enabled"] is False
    assert saved["stage_map"]["qualifiedtobuy"] == "qualified"


# --- AC: test/sandbox/internal rows stripped by rule -------------------


def _rows():
    return [
        {"id": "1", "email": "real.prospect@customer.com", "company_name": "Customer Co", "stage": "qualifiedtobuy"},
        {"id": "2", "email": "qa+test1@ourcompany.com", "company_name": "Test Account", "stage": "appointmentscheduled"},
        {"id": "3", "email": "dev@sandbox.hubspot.com", "company_name": "Sandbox Co", "stage": "closedwon"},
        {"id": "4", "email": "paul@ourcompany.com", "company_name": "Internal", "stage": "closedwon"},
        {"id": "5", "email": "another.real@bigcustomer.com", "company_name": "Big Customer", "stage": "contractsent"},
    ]


def test_apply_cleaning_rules_strips_test_sandbox_and_internal_rows():
    """AC: Test, sandbox and internal rows are stripped by rule."""
    from app.cleaning.rules import DEFAULT_CLEANING_RULES, apply_cleaning_rules

    result = apply_cleaning_rules(_rows(), DEFAULT_CLEANING_RULES)

    kept_ids = {row["id"] for row in result.rows}
    assert kept_ids == {"1", "5"}


def test_apply_cleaning_rules_normalizes_non_standard_stage_ids():
    """AC: Non-standard stage IDs are normalized to a standard set."""
    from app.cleaning.rules import DEFAULT_CLEANING_RULES, apply_cleaning_rules

    result = apply_cleaning_rules(_rows(), DEFAULT_CLEANING_RULES)

    by_id = {row["id"]: row for row in result.rows}
    # Raw HubSpot internal stage ids are mapped onto the standard set.
    assert by_id["1"]["stage"] == "qualified"
    assert by_id["5"]["stage"] == "negotiation"
    # Every surviving row's stage is one of the standard values, never a
    # raw/unmapped HubSpot internal id passed through untouched.
    standard_stages = set(DEFAULT_CLEANING_RULES.stage_map.values())
    assert all(row["stage"] in standard_stages for row in result.rows)


def test_apply_cleaning_rules_leaves_unknown_stage_ids_alone():
    """A stage id with no mapping entry is passed through unchanged rather
    than dropped or blanked — normalization only rewrites known ids."""
    from app.cleaning.rules import DEFAULT_CLEANING_RULES, apply_cleaning_rules

    rows = [{"id": "9", "email": "x@realcustomer.com", "company_name": "Real", "stage": "some-custom-stage"}]
    result = apply_cleaning_rules(rows, DEFAULT_CLEANING_RULES)
    assert result.rows[0]["stage"] == "some-custom-stage"


# --- AC: each rule shows how many rows it removed -----------------------


def test_apply_cleaning_rules_reports_rows_removed_per_rule():
    """AC: Each rule shows how many rows it removed."""
    from app.cleaning.rules import DEFAULT_CLEANING_RULES, apply_cleaning_rules

    result = apply_cleaning_rules(_rows(), DEFAULT_CLEANING_RULES)

    counts = {rc.rule_id: rc.rows_removed for rc in result.rule_counts}
    assert counts["strip_test_rows"] == 1
    assert counts["strip_sandbox_rows"] == 1
    assert counts["strip_internal_rows"] == 1


def test_disabled_strip_rule_removes_nothing_and_reports_zero():
    from app.cleaning.rules import CleaningRules, StripRule, apply_cleaning_rules

    rules = CleaningRules(
        strip_rules=[
            StripRule(id="strip_test_rows", enabled=False),
            StripRule(id="strip_sandbox_rows", enabled=True),
            StripRule(id="strip_internal_rows", enabled=True),
        ],
        stage_map={},
    )
    # Matches ONLY strip_test_rows (external domain, so strip_internal_rows
    # doesn't also claim it) — isolates the effect of disabling one rule.
    rows = [{"id": "t1", "email": "qa+test1@external-test-domain.com", "company_name": "Test Account", "stage": "new"}]
    result = apply_cleaning_rules(rows, rules)
    counts = {rc.rule_id: rc.rows_removed for rc in result.rule_counts}
    assert counts["strip_test_rows"] == 0
    # The row that would have matched strip_test_rows now survives.
    assert "t1" in {row["id"] for row in result.rows}


# --- POST /companies/{id}/cleaning-rules/preview ------------------------


def test_preview_cleaning_rules_applies_companys_saved_rules_and_counts():
    """End-to-end: preview endpoint applies the company's own saved rule
    config to a batch of rows and reports per-rule removal counts, scoped
    strictly to that company's configuration."""
    company_id = _create_company()
    resp = client.post(f"/companies/{company_id}/cleaning-rules/preview", json={"rows": _rows()})
    assert resp.status_code == 200
    body = resp.json()

    assert len(body["rows"]) == 2
    counts = {rc["rule_id"]: rc["rows_removed"] for rc in body["rule_counts"]}
    assert counts["strip_test_rows"] == 1
    assert counts["strip_sandbox_rows"] == 1
    assert counts["strip_internal_rows"] == 1


def test_preview_cleaning_rules_unknown_company_returns_404():
    resp = client.post(f"/companies/{uuid.uuid4()}/cleaning-rules/preview", json={"rows": []})
    assert resp.status_code == 404


def test_preview_cleaning_rules_requires_authentication():
    company_id = _create_company()
    app.dependency_overrides.pop(require_ainative_user, None)
    resp = client.post(f"/companies/{company_id}/cleaning-rules/preview", json={"rows": []})
    assert resp.status_code == 401


def test_preview_uses_each_companys_own_rules_not_a_shared_default():
    """A company that disabled a strip rule must see that reflected in its
    own preview, while another company's default config is untouched."""
    company_a = _create_company("Company A")
    company_b = _create_company("Company B")

    client.put(
        f"/companies/{company_a}/cleaning-rules",
        json={
            "strip_rules": [
                {"id": "strip_test_rows", "enabled": False},
                {"id": "strip_sandbox_rows", "enabled": True},
                {"id": "strip_internal_rows", "enabled": True},
            ],
            "stage_map": {},
        },
    )

    resp_a = client.post(f"/companies/{company_a}/cleaning-rules/preview", json={"rows": _rows()})
    resp_b = client.post(f"/companies/{company_b}/cleaning-rules/preview", json={"rows": _rows()})

    counts_a = {rc["rule_id"]: rc["rows_removed"] for rc in resp_a.json()["rule_counts"]}
    counts_b = {rc["rule_id"]: rc["rows_removed"] for rc in resp_b.json()["rule_counts"]}
    assert counts_a["strip_test_rows"] == 0
    assert counts_b["strip_test_rows"] == 1


# --- DoD: row-level security test ---------------------------------------


def test_cleaning_rules_are_isolated_per_company_row_level_security():
    """DoD: Row-level security test passes.

    Company A's saved cleaning-rule config must never be visible, nor
    editable, through Company B's id.
    """
    company_a = _create_company("Company A")
    company_b = _create_company("Company B")

    client.put(
        f"/companies/{company_a}/cleaning-rules",
        json={
            "strip_rules": [
                {"id": "strip_test_rows", "enabled": False},
                {"id": "strip_sandbox_rows", "enabled": False},
                {"id": "strip_internal_rows", "enabled": False},
            ],
            "stage_map": {"custom-stage": "won"},
        },
    )

    rules_a = client.get(f"/companies/{company_a}/cleaning-rules").json()
    rules_b = client.get(f"/companies/{company_b}/cleaning-rules").json()

    assert rules_a["stage_map"].get("custom-stage") == "won"
    # Company B never sees company A's edits — it still has the defaults.
    assert rules_b["stage_map"].get("custom-stage") is None
    sandbox_rule_b = next(r for r in rules_b["strip_rules"] if r["id"] == "strip_sandbox_rows")
    assert sandbox_rule_b["enabled"] is True

    resp_wrong_id = client.get(f"/companies/{uuid.uuid4()}/cleaning-rules")
    assert resp_wrong_id.status_code == 404
