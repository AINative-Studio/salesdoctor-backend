"""SD-11: One shared connector contract, exposed per-company.
SD-07: GET /companies/{id}/connections, a connected/not_connected status
per tool.
SD-08: Paste (and remove) an API key or access token for a tool.
SD-10: POST /companies/{id}/connections/{tool}/test, a one-shot check of
whether a saved key works and whether it has write access.
SD-12: GET /companies/{id}/sync-runs, a log of every sync run.
SD-09: DELETE above also revokes upstream access for an OAuth-backed tool
(google_analytics, google_ads) -- see app/routers/oauth_connections.py for
the oauth/start and oauth/callback routes themselves.

Endpoints:
- GET    /companies/{id}/connections               (SD-07)
- PUT    /companies/{id}/connections/{tool}        (SD-08)
- DELETE /companies/{id}/connections/{tool}        (SD-08, SD-09 revoke)
- POST   /companies/{id}/connections/{tool}/test   (SD-10)
- POST   /companies/{id}/connections/{tool}/sync   (SD-11)
- GET    /companies/{id}/connections/{tool}/status (SD-11)
- GET    /companies/{id}/sync-runs                 (SD-12)

Every tool is reached through the same routes, dispatching to whichever
connector is registered under `{tool}` (app/connectors/registry.py) or,
for SD-08's key storage, scoped by (company_id, tool) in the credential
store — adding a new tool never means adding a new route. The sync-runs
log reads the same SD-11 store across every tool for one company, so
admins can see what ran and what failed without picking a tool first.

SD-07's list endpoint reports "connected" / "not_connected" per tool using
the connector contract's own test_connection() — the only real signal
available before the credential vault (SD-08) lands. A tool with no
credentials configured simply fails test_connection() and is reported
"not_connected" (AC: "A tool with no key shows as not connected, never as
empty data") rather than being omitted from the list.

SD-10's test endpoint reports "works"/"fails" from that same
test_connection() signal, plus a separate write_access field from the
connector's write_access_signal() (BaseConnector, SD-11). That signal is
only as real as what each connector can actually tell: today exactly one
registered connector (Stripe) has a structural read/write signal — its
Restricted-key (rk_...) requirement — so it reports "read_only" or
"write"; every other connector has no such signal yet and reports
"unknown" rather than a fabricated guess (see docs/gap-analysis.md and
the SD-10 issue's sizing note: generic write-access detection does not
generalize as one shared mechanism across tool types, so real detection
is built only where a real signal exists, and "unknown" is reported
honestly everywhere else). `warning` is True only when write_access is
the known value "write" — never for "unknown".
"""
from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.auth.ainative_auth import require_ainative_user
from app.connectors.base import BaseConnector, ConnectorStatus, SyncRun
from app.connectors.google_oauth import is_google_oauth_tool
from app.connectors.registry import CONNECTOR_REGISTRY
from app.credential_vault import decrypt_value, encrypt_value, mask_value
from app.routers.oauth_connections import revoke_oauth_credential
from app.stores.companies import companies_store
from app.stores.connection_credentials import connection_credentials_store
from app.stores.sync_runs import all_runs, latest_run, record_run

router = APIRouter()


class ConnectionSummary(BaseModel):
    tool: str
    status: str  # "connected" | "not_connected"


class ConnectionList(BaseModel):
    connections: list[ConnectionSummary]


class SaveConnectionKeyRequest(BaseModel):
    """Request body for PUT /companies/{id}/connections/{tool}."""

    api_key: str = Field(..., min_length=1, max_length=8192)


class ConnectionTestResult(BaseModel):
    """Response for POST /companies/{id}/connections/{tool}/test.

    AC: "A test reports works, fails or has write access." / "A key with
    write access is flagged as a warning." `write_access` is one of
    "read_only", "write" or "unknown" — "unknown" is the honest report for
    any connector with no real write-access signal (see module docstring
    and BaseConnector.write_access_signal()), never a fabricated guess.
    `warning` is only ever True when `write_access` is the known value
    "write".
    """

    tool: str
    works: bool
    write_access: str  # "read_only" | "write" | "unknown"
    warning: bool


class ConnectionKeyResponse(BaseModel):
    """Response for PUT /companies/{id}/connections/{tool}.

    Deliberately carries only a masked value (AC: "never shown again
    after saving") — never the raw key, encrypted or otherwise.
    """

    tool: str
    connected: bool
    masked_key: str


def _require_company(company_id: str) -> None:
    if company_id not in companies_store:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")


def _require_connector(tool: str):
    connector_cls = CONNECTOR_REGISTRY.get(tool)
    if connector_cls is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown connector tool: {tool}")
    return connector_cls


def _instantiate_connector(connector_cls, company_id: str, tool: str) -> BaseConnector:
    """Build a connector instance for one company's sync/status/test call.

    A connector that takes a per-company API key (like HubSpotConnector)
    gets the company's own saved, decrypted credential — never another
    company's (row-level isolation, same scoping as the credential store
    itself). Older stub connectors with a no-arg constructor still build
    exactly as before; SD-11's contract never required a constructor
    signature, so this stays backward compatible with every connector
    already registered.
    """
    credential = connection_credentials_store.get((company_id, tool))
    api_key = decrypt_value(credential["encrypted_value"]) if credential else None
    try:
        return connector_cls(api_key=api_key, company_id=company_id)
    except TypeError:
        return connector_cls()


@router.get("/companies/{company_id}/connections", response_model=ConnectionList)
async def list_connections(
    company_id: str,
    user: dict = Depends(require_ainative_user),
) -> ConnectionList:
    _require_company(company_id)

    summaries: list[ConnectionSummary] = []
    for tool, connector_cls in CONNECTOR_REGISTRY.items():
        connector = _instantiate_connector(connector_cls, company_id, tool)
        reachable = await connector.test_connection()
        summaries.append(
            ConnectionSummary(
                tool=tool,
                status="connected" if reachable else "not_connected",
            )
        )
    return ConnectionList(connections=summaries)


@router.put("/companies/{company_id}/connections/{tool}", response_model=ConnectionKeyResponse)
async def save_connection_key(
    company_id: str,
    tool: str,
    body: SaveConnectionKeyRequest,
    user: dict = Depends(require_ainative_user),
) -> ConnectionKeyResponse:
    """Paste (or replace) an API key/access token for a tool.

    AC: saved through the credential vault, encrypted; never logged; never
    shown again after saving. Scoped strictly by company_id (row-level
    isolation), same as sync_connection below.
    """
    _require_company(company_id)

    encrypted_value = encrypt_value(body.api_key)
    masked_value = mask_value(body.api_key)
    connection_credentials_store[(company_id, tool)] = {
        "tool": tool,
        "encrypted_value": encrypted_value,
        "masked_value": masked_value,
    }

    return ConnectionKeyResponse(tool=tool, connected=True, masked_key=masked_value)


@router.delete("/companies/{company_id}/connections/{tool}", response_model=ConnectionKeyResponse)
async def delete_connection_key(
    company_id: str,
    tool: str,
    user: dict = Depends(require_ainative_user),
) -> ConnectionKeyResponse:
    """Remove a previously saved key for a tool. AC: "A key can be removed
    or replaced" — this covers removal; PUT above covers replace.

    SD-09 AC: "Disconnecting revokes the access." For a Google-OAuth-backed
    tool (google_analytics, google_ads), the stored access/refresh token is
    revoked at Google (app.connectors.google_oauth.revoke_token, via
    revoke_oauth_credential) before the local credential is removed. A
    plain API-key tool (e.g. hubspot) has no upstream OAuth grant, so
    revoke_oauth_credential is a no-op for it -- never calls out to Google.
    """
    _require_company(company_id)

    if is_google_oauth_tool(tool):
        await revoke_oauth_credential(company_id, tool)

    existing = connection_credentials_store.pop((company_id, tool), None)
    if existing is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No saved connection for tool: {tool}")

    return ConnectionKeyResponse(tool=tool, connected=False, masked_key=existing["masked_value"])


@router.post(
    "/companies/{company_id}/connections/{tool}/test",
    response_model=ConnectionTestResult,
)
async def test_connection(
    company_id: str,
    tool: str,
    user: dict = Depends(require_ainative_user),
) -> ConnectionTestResult:
    """SD-10: one-shot check of a saved connection -- works/fails, plus
    whether the configured credential has write access, if that can be
    told at all.

    Read-only by design (DoD: "Read-only connectors"): only
    test_connection() and write_access_signal() are called here -- never
    sync()/fetch_rows(), so testing a connection never pulls or writes
    rows. Scoped strictly by company_id (row-level isolation), same as
    sync_connection below -- the company's own saved credential is the
    only one ever read for this check.
    """
    _require_company(company_id)
    connector_cls = _require_connector(tool)

    connector = _instantiate_connector(connector_cls, company_id, tool)
    works = await connector.test_connection()
    write_access = connector.write_access_signal()
    warning = write_access == "write"

    return ConnectionTestResult(
        tool=tool,
        works=works,
        write_access=write_access,
        warning=warning,
    )


@router.post("/companies/{company_id}/connections/{tool}/sync", response_model=SyncRun)
async def sync_connection(
    company_id: str,
    tool: str,
    user: dict = Depends(require_ainative_user),
) -> SyncRun:
    _require_company(company_id)
    connector_cls = _require_connector(tool)

    connector = _instantiate_connector(connector_cls, company_id, tool)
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
