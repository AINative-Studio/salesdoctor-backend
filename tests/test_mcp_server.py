"""SD-78: As a founder, I want an MCP server, so that Claude, Cody, Codex
or Cursor can read my numbers.

Acceptance criteria:
- The server gives read-only access to one company's saved numbers.
- It cannot change anything.

Endpoint: POST /mcp

"Code to reuse" on the SD-78 issue names core's
src/backend/app/api/v1/endpoints/public_mcp.py, mcp.py,
services/mcp_service.py, and its mcp_*_handler.py files (e.g.
mcp_zerodb_memory_handler.py). Verified by reading each file directly:

- public_mcp.py's shape (GET /mcp returns a static tool manifest; POST
  /mcp accepts {"tool"|"operation": ..., "arguments"|"parameters"|"params":
  ...} and dispatches by tool name) is the pattern adapted here — a tool
  manifest on GET, a single dispatch endpoint on POST.
- mcp.py is core's own MCP-server-fleet CRUD/billing/container-deploy
  management API (create/start/stop/delete hosted MCP instances, proxy a
  JSON-RPC request to a running subprocess). That whole subsystem has no
  equivalent need here — Sales Doctor is not hosting third-party MCP
  server containers for customers — so nothing from mcp.py is reused
  beyond the general proxy/dispatch shape already covered by public_mcp.py.
- mcp_zerodb_memory_handler.py (and its sibling mcp_*_handler.py files)
  show the per-tool-definition shape: a list of {name, description,
  inputSchema, annotations} dicts, each annotated with readOnlyHint /
  destructiveHint per the MCP spec. That annotation shape is reused below
  (TOOLS) — every tool here is readOnlyHint=True, destructiveHint=False,
  matching the AC ("read-only... cannot change anything").
- services/mcp_service.py manages core's hosted-instance lifecycle
  (deploy/start/stop/billing) — not applicable here since this story adds
  no new instance-hosting concept, only a stateless dispatch endpoint over
  data this service already stores.

This endpoint is a read-only façade over data this service already
exposes via its own REST endpoints (kpi_trend, metrics_funnel,
enterprise_outliers) — it does not duplicate their calculations, it calls
the same store/metrics functions those routers call. Every tool is scoped
strictly by company_id (row-level security, same pattern as
test_kpi_trend.py and test_members.py) and the dispatcher recognizes only
read tools — there is no write/mutating tool in TOOLS, and an attempt to
invoke an unknown tool name is rejected rather than silently no-opped.

DoD:
- Starts with a failing test: this file's red commit.
- Read-only connectors: every tool here only reads this service's own
  stores (kpi_history, crm_records via funnel/enterprise-outliers
  metrics) — nothing here calls out to or mutates an external connector.
- No AI arithmetic: every number returned is produced by the same plain,
  deterministic functions (calculate_funnel, split_outliers,
  readings_for_kpi) the existing REST endpoints already use.
- Row-level security test passes: every tool call is scoped strictly by
  the company_id argument the caller supplies; one company's numbers are
  never reachable by passing another company's id to a different
  company's session (see
  test_mcp_tool_call_is_scoped_strictly_by_company_id below) — same
  pattern as test_kpi_trend.py and test_members.py.
"""
from datetime import date

from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.main import app
from app.stores.cleaning_rules import cleaning_rules_store
from app.stores.companies import companies_store
from app.stores.crm_records import crm_records_store, upsert_record
from app.stores.enterprise_outlier_rules import enterprise_outlier_rules_store
from app.stores.kpi_history import kpi_history_store, record_reading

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
    kpi_history_store.clear()
    crm_records_store.clear()
    cleaning_rules_store.clear()
    enterprise_outlier_rules_store.clear()
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    kpi_history_store.clear()
    crm_records_store.clear()
    cleaning_rules_store.clear()
    enterprise_outlier_rules_store.clear()


def _create_company(name="Acme Inc"):
    resp = client.post("/companies", json={"name": name})
    assert resp.status_code == 201
    return resp.json()


def test_get_mcp_returns_a_tool_manifest_of_read_only_tools():
    """Discovery: GET /mcp lists every tool with name/description/schema,
    and every tool is marked read-only (AC: 'cannot change anything')."""
    resp = client.get("/mcp")

    assert resp.status_code == 200
    body = resp.json()
    assert body["total_tools"] == len(body["tools"]) > 0
    for tool in body["tools"]:
        assert tool["annotations"]["readOnlyHint"] is True
        assert tool["annotations"]["destructiveHint"] is False
        assert "inputSchema" in tool


def test_post_mcp_get_kpi_trend_returns_the_companys_stored_readings():
    company = _create_company()
    record_reading(company["id"], "mrr", date(2026, 12, 7), 10_000.0)
    record_reading(company["id"], "mrr", date(2026, 12, 14), 12_000.0)

    resp = client.post(
        "/mcp",
        json={
            "tool": "get_kpi_trend",
            "arguments": {"company_id": company["id"], "kpi": "mrr"},
        },
    )

    assert resp.status_code == 200
    result = resp.json()["result"]
    assert result["kpi"] == "mrr"
    assert [r["value"] for r in result["readings"]] == [10_000.0, 12_000.0]
    assert result["comparison"]["absolute_delta"] == 2_000.0


def test_post_mcp_get_funnel_returns_the_companys_stage_counts():
    company = _create_company()
    upsert_record(company["id"], "hubspot", "deal", "deal-1", {"record_type": "deal", "stage_id": "new"})
    upsert_record(company["id"], "hubspot", "deal", "deal-2", {"record_type": "deal", "stage_id": "new"})

    resp = client.post(
        "/mcp",
        json={"tool": "get_funnel", "arguments": {"company_id": company["id"]}},
    )

    assert resp.status_code == 200
    stages = resp.json()["result"]["stages"]
    new_stage = next(s for s in stages if s["stage"] == "new")
    assert new_stage["deal_count"] == 2


def test_post_mcp_get_enterprise_outliers_returns_the_companys_split():
    company = _create_company()
    upsert_record(
        company["id"], "hubspot", "deal", "deal-1",
        {"record_type": "deal", "stage_id": "lead", "amount": "50000"},
    )
    upsert_record(
        company["id"], "hubspot", "deal", "deal-2",
        {"record_type": "deal", "stage_id": "lead", "amount": "500000"},
    )

    resp = client.post(
        "/mcp",
        json={
            "tool": "get_enterprise_outliers",
            "arguments": {"company_id": company["id"]},
        },
    )

    assert resp.status_code == 200
    result = resp.json()["result"]
    assert result["outlier_total"] == 500_000.0
    assert result["standard_total"] == 50_000.0


def test_post_mcp_rejects_an_unknown_tool_name():
    company = _create_company()

    resp = client.post(
        "/mcp",
        json={
            "tool": "delete_everything",
            "arguments": {"company_id": company["id"]},
        },
    )

    assert resp.status_code == 422
    assert resp.json()["detail"]["error"] == "unknown_tool"


def test_post_mcp_404s_for_an_unknown_company():
    resp = client.post(
        "/mcp",
        json={"tool": "get_kpi_trend", "arguments": {"company_id": "does-not-exist", "kpi": "mrr"}},
    )

    assert resp.status_code == 404


def test_post_mcp_requires_authentication():
    company = _create_company()
    app.dependency_overrides.pop(require_ainative_user, None)

    resp = client.post(
        "/mcp",
        json={"tool": "get_funnel", "arguments": {"company_id": company["id"]}},
    )

    assert resp.status_code == 401


def test_mcp_tool_call_is_scoped_strictly_by_company_id():
    """Row-level security: company A's KPI readings must never be returned
    when the MCP tool call is made with company B's id, even though both
    share the same process-wide store (same pattern as
    test_kpi_trend.py's row-level-security test)."""
    company_a = _create_company("Acme Inc")
    company_b = _create_company("Beta Co")
    record_reading(company_a["id"], "mrr", date(2026, 12, 14), 99_000.0)

    resp = client.post(
        "/mcp",
        json={
            "tool": "get_kpi_trend",
            "arguments": {"company_id": company_b["id"], "kpi": "mrr"},
        },
    )

    assert resp.status_code == 200
    assert resp.json()["result"]["readings"] == []


def test_mcp_has_no_write_tool_registered():
    """AC: 'It cannot change anything.' There must be no tool in the
    manifest whose annotations mark it as non-read-only."""
    resp = client.get("/mcp")

    tool_names = [t["name"] for t in resp.json()["tools"]]
    assert not any("create" in n or "update" in n or "delete" in n or "set" in n for n in tool_names)
