"""SD-11: One shared connector contract, exposed per-company.

Endpoints:
- POST /companies/{id}/connections/{tool}/sync
- GET  /companies/{id}/connections/{tool}/status

Every tool is reached through the same two routes, dispatching to
whichever connector is registered under `{tool}` (app/connectors/registry.py)
— adding a new tool never means adding a new route.
"""
from fastapi import APIRouter, Depends, HTTPException, status

from app.auth.ainative_auth import require_ainative_user
from app.connectors.base import ConnectorStatus, SyncRun
from app.connectors.registry import CONNECTOR_REGISTRY
from app.stores.companies import companies_store
from app.stores.sync_runs import latest_run, record_run

router = APIRouter()


def _require_company(company_id: str) -> None:
    if company_id not in companies_store:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")


def _require_connector(tool: str):
    connector_cls = CONNECTOR_REGISTRY.get(tool)
    if connector_cls is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown connector tool: {tool}")
    return connector_cls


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
