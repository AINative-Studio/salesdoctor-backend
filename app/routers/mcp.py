"""SD-78: As a founder, I want an MCP server, so that Claude, Cody, Codex
or Cursor can read my numbers.

Endpoints:
- GET /mcp   static tool manifest (discovery)
- POST /mcp  dispatch a tool call

Acceptance criteria:
- The server gives read-only access to one company's saved numbers.
- It cannot change anything.

"Code to reuse" on the SD-78 issue names core's
src/backend/app/api/v1/endpoints/public_mcp.py, mcp.py,
services/mcp_service.py, and its mcp_*_handler.py files. See
tests/test_mcp_server.py's module docstring for what was read and what
was/was not adapted from each:

- public_mcp.py's GET-manifest / POST-dispatch shape is adapted directly
  below (MCPToolManifestResponse-equivalent on GET, a {"tool", "arguments"}
  body dispatched by name on POST).
- mcp.py is core's hosted-MCP-server-fleet management API (billing,
  container deploy/start/stop, JSON-RPC proxy to a subprocess) — none of
  that applies here; this story adds a stateless dispatch endpoint over
  data this service already stores, not a new hosted-instance concept.
- mcp_zerodb_memory_handler.py's per-tool dict shape (name, description,
  inputSchema, annotations with readOnlyHint/destructiveHint/
  openWorldHint) is reused for TOOLS below.
- services/mcp_service.py (instance lifecycle) does not apply — no new
  instance-hosting concept is introduced by this story.

This is a read-only façade: every tool below calls the exact same
store/metrics functions the existing REST endpoints
(app/routers/kpi_trend.py, metrics_funnel.py, enterprise_outliers.py)
already call, rather than re-implementing any calculation. Every tool is
scoped strictly by the caller-supplied company_id (row-level security).

There is deliberately no write tool registered (AC: "It cannot change
anything") — e.g. no "set_enterprise_outliers_threshold" tool, even
though the matching REST endpoint (PUT .../threshold) exists, since this
story's DoD is "Read-only connectors" and "Row-level security test
passes" for read access only. Exposing that PUT as an MCP tool is outside
this story's scope and would need its own story if wanted.
"""
from typing import Any, Callable, Dict

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from app.auth.ainative_auth import require_ainative_user
from app.metrics.enterprise_outliers import split_outliers
from app.metrics.funnel import calculate_funnel
from app.stores.cleaning_rules import get_cleaning_rules
from app.stores.companies import companies_store
from app.stores.crm_records import records_for_company
from app.stores.enterprise_outlier_rules import get_threshold
from app.stores.kpi_history import readings_for_kpi

router = APIRouter()


def _require_company(company_id: str) -> None:
    if company_id not in companies_store:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")


def _calculate_delta(current: float, previous: float) -> dict:
    """Same port of smb-dash's calculateDelta as app/routers/kpi_trend.py
    uses — kept duplicated here (not imported) because the REST router's
    version is a private module-level helper, not part of its public API;
    swapping either in isolation must not accidentally change the other.
    """
    absolute = current - previous
    percent = ((current - previous) / abs(previous)) * 100 if previous != 0 else None
    return {
        "current_value": current,
        "previous_value": previous,
        "absolute_delta": absolute,
        "percent_delta": percent,
    }


def _tool_get_kpi_trend(args: Dict[str, Any]) -> dict:
    company_id = args["company_id"]
    kpi = args["kpi"]
    _require_company(company_id)

    readings = readings_for_kpi(company_id, kpi)
    comparison = None
    if len(readings) >= 2:
        comparison = _calculate_delta(readings[-1].value, readings[-2].value)

    return {
        "kpi": kpi,
        "readings": [r.model_dump(mode="json") for r in readings],
        "comparison": comparison,
    }


def _tool_get_funnel(args: Dict[str, Any]) -> dict:
    company_id = args["company_id"]
    _require_company(company_id)

    deals = [row for row in records_for_company(company_id) if row.get("record_type") == "deal"]
    stage_map = get_cleaning_rules(company_id).stage_map
    stages = calculate_funnel(deals, stage_map)
    return {"stages": [s.model_dump() for s in stages]}


def _tool_get_enterprise_outliers(args: Dict[str, Any]) -> dict:
    company_id = args["company_id"]
    _require_company(company_id)

    deals = [row for row in records_for_company(company_id) if row.get("record_type") == "deal"]
    threshold = get_threshold(company_id)
    return split_outliers(deals, threshold).model_dump()


# Every tool is readOnlyHint=True / destructiveHint=False (AC: "It cannot
# change anything") — enforced by
# tests/test_mcp_server.py::test_mcp_has_no_write_tool_registered and
# ::test_get_mcp_returns_a_tool_manifest_of_read_only_tools.
TOOLS: Dict[str, Dict[str, Any]] = {
    "get_kpi_trend": {
        "description": "Every stored multi-week reading for one company's one KPI, plus the latest-vs-previous comparison.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "company_id": {"type": "string", "description": "The company to read"},
                "kpi": {"type": "string", "description": "The KPI name, e.g. 'mrr'"},
            },
            "required": ["company_id", "kpi"],
        },
        "annotations": {
            "title": "Get KPI Trend",
            "readOnlyHint": True,
            "destructiveHint": False,
            "openWorldHint": False,
        },
        "handler": _tool_get_kpi_trend,
    },
    "get_funnel": {
        "description": "Deal counts and stage-to-stage conversion rates for one company's synced CRM deals.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "company_id": {"type": "string", "description": "The company to read"},
            },
            "required": ["company_id"],
        },
        "annotations": {
            "title": "Get Funnel",
            "readOnlyHint": True,
            "destructiveHint": False,
            "openWorldHint": False,
        },
        "handler": _tool_get_funnel,
    },
    "get_enterprise_outliers": {
        "description": "One company's deals split into standard vs. enterprise-outlier groups at that company's saved threshold, with each group's total.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "company_id": {"type": "string", "description": "The company to read"},
            },
            "required": ["company_id"],
        },
        "annotations": {
            "title": "Get Enterprise Outliers",
            "readOnlyHint": True,
            "destructiveHint": False,
            "openWorldHint": False,
        },
        "handler": _tool_get_enterprise_outliers,
    },
}


class MCPToolCall(BaseModel):
    tool: str
    arguments: Dict[str, Any] = {}


@router.get("/mcp")
async def mcp_tool_manifest(
    user: dict = Depends(require_ainative_user),
) -> dict:
    """Static tool manifest — names, descriptions, input schemas, and
    read-only annotations for every tool this server exposes. Lets an MCP
    client (Claude, Cody, Codex, Cursor) discover tools without any
    out-of-band documentation.
    """
    tools = [
        {
            "name": name,
            "description": spec["description"],
            "inputSchema": spec["inputSchema"],
            "annotations": spec["annotations"],
        }
        for name, spec in TOOLS.items()
    ]
    return {
        "schema_version": "1.0",
        "name": "Sales Doctor MCP",
        "description": "Read-only access to one company's saved numbers (KPIs, funnel, enterprise outliers).",
        "endpoint": "POST /mcp",
        "auth": "X-API-Key header or Authorization: Bearer <AINative key>",
        "total_tools": len(tools),
        "tools": tools,
    }


@router.post("/mcp")
async def mcp_tool_call(
    body: MCPToolCall,
    user: dict = Depends(require_ainative_user),
) -> dict:
    """Dispatch one read-only tool call by name (AC: 'read-only access to
    one company's saved numbers'; 'it cannot change anything').

    Every tool handler takes the full `arguments` dict and is itself
    responsible for requiring and scoping by `company_id` — there is no
    generic company lookup here, since not every tool necessarily takes
    the same shape of argument (kept deliberately per-tool rather than
    forcing every future tool through one shared signature).
    """
    spec = TOOLS.get(body.tool)
    if spec is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "error": "unknown_tool",
                "message": f"Unknown tool '{body.tool}'. Available tools: {sorted(TOOLS.keys())}",
            },
        )

    handler: Callable[[Dict[str, Any]], dict] = spec["handler"]
    result = handler(body.arguments)
    return {"tool": body.tool, "result": result}
