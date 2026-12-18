"""SD-11: One shared connector contract, exposed per-company.
SD-07: GET /companies/{id}/connections, a connected/not_connected status
per tool.
SD-12: GET /companies/{id}/sync-runs, a log of every sync run.

Endpoints:
- GET  /companies/{id}/connections               (SD-07)
- POST /companies/{id}/connections/{tool}/sync    (SD-11)
- GET  /companies/{id}/connections/{tool}/status  (SD-11)
- GET  /companies/{id}/sync-runs                  (SD-12)

Every tool is reached through the same routes, dispatching to whichever
connector is registered under `{tool}` (app/connectors/registry.py) —
adding a new tool never means adding a new route. The sync-runs log reads
the same SD-11 store across every tool for one company, so admins can see
what ran and what failed without picking a tool first.

SD-07's list endpoint reports "connected" / "not_connected" per tool using
the connector contract's own test_connection() — the only real signal
available before the credential vault (SD-08) lands. A tool with no
credentials configured simply fails test_connection() and is reported
"not_connected" (AC: "A tool with no key shows as not connected, never as
empty data") rather than being omitted from the list.
"""
from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from app.auth.ainative_auth import require_ainative_user
from app.connectors.base import ConnectorStatus, SyncRun
from app.connectors.registry import CONNECTOR_REGISTRY
from app.stores.companies import companies_store
from app.stores.sync_runs import all_runs, latest_run, record_run

router = APIRouter()


class ConnectionSummary(BaseModel):
    tool: str
    status: str  # "connected" | "not_connected"


class ConnectionList(BaseModel):
    connections: list[ConnectionSummary]


def _require_company(company_id: str) -> None:
    if company_id not in companies_store:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")


def _require_connector(tool: str):
    connector_cls = CONNECTOR_REGISTRY.get(tool)
    if connector_cls is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown connector tool: {tool}")
    return connector_cls


@router.get("/companies/{company_id}/connections", response_model=ConnectionList)
async def list_connections(
    company_id: str,
    user: dict = Depends(require_ainative_user),
) -> ConnectionList:
    _require_company(company_id)

    summaries: list[ConnectionSummary] = []
    for tool, connector_cls in CONNECTOR_REGISTRY.items():
        connector = connector_cls()
        reachable = await connector.test_connection()
        summaries.append(
            ConnectionSummary(
                tool=tool,
                status="connected" if reachable else "not_connected",
            )
        )
    return ConnectionList(connections=summaries)


@router.post("/companies/{company_id}/connections/{tool}/sync", response_model=SyncRun)
async def sync_connection(
    company_id: str,
    tool: str,
    user: dict = Depends(require_ainative_user),
) -> SyncRun:
    _require_company(company_id)
    connector_cls = _require_connector(tool)

    connector = connector_cls()
    run = await connector.sync()
    # Scoped strictly by company_id so one company's runs are never
    # reachable through another company's id (row-level isolation).
    record_run(company_id, run)
    return run


@router.get("/companies/{company_id}/connections/{tool}/status", response_model=ConnectorStatus)
async def connection_status(
    company_id: str,
    tool: str,
    user: dict = Depends(require_ainative_user),
) -> ConnectorStatus:
    _require_company(company_id)
    _require_connector(tool)

    return ConnectorStatus(tool=tool, last_sync=latest_run(company_id, tool))


@router.get("/companies/{company_id}/sync-runs", response_model=List[SyncRun])
async def list_sync_runs(
    company_id: str,
    user: dict = Depends(require_ainative_user),
) -> List[SyncRun]:
    """SD-12: a log of every sync run for this company, across every tool.

    Each run shows time (started_at/ended_at), tool, rows_read and error —
    all_runs() reads the SD-11 store, which only ever appends, so a failed
    run is simply the next entry and never erases an earlier good run's
    record.
    """
    _require_company(company_id)
    return all_runs(company_id)
