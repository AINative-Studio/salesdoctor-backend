"""SD-09: As an owner, I want to sign in with OAuth for tools that use it,
so that I don't handle keys for Google tools.

Endpoints:
- GET /companies/{company_id}/connections/{tool}/oauth/start    -- redirect
  the owner to Google's consent screen for a Google-backed tool
  (google_analytics, google_ads).
- GET /companies/{company_id}/connections/{tool}/oauth/callback -- exchange
  the authorization code for access+refresh tokens, store them through the
  same credential vault every other connector's credentials go through
  (SD-08), then return the owner to the Connections page.

Acceptance criteria:
- The OAuth sign-in completes and returns the owner to the Connections
  page -- the callback redirects to settings.frontend_url (AC note: no
  real deployed frontend exists yet, so this is a configurable env var
  defaulting to a localhost placeholder; see the PR description).
- Only read access is requested -- each tool's scope in
  app.connectors.google_oauth.GOOGLE_OAUTH_SCOPES is its minimal readonly
  scope, never a broader/write scope.
- Disconnecting revokes the access -- handled in app/routers/connections.py
  (delete_connection_key), which calls revoke_oauth_credential below for
  any OAuth-backed tool before removing the stored credential.

Row-level security: both routes are scoped strictly by company_id, same as
every other connections endpoint (app/routers/connections.py) -- the state
parameter embeds and the callback re-checks company_id, so a state signed
for one company can never be redeemed under another company's id.
"""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import RedirectResponse

from app.auth.ainative_auth import require_ainative_user
from app.config import settings
from app.connectors.google_oauth import (
    build_authorization_url,
    decode_state,
    encode_state,
    exchange_code_for_tokens,
    is_google_oauth_tool,
    revoke_token,
)
from app.credential_vault import decrypt_value, encrypt_value, mask_value
from app.stores.companies import companies_store
from app.stores.connection_credentials import connection_credentials_store

router = APIRouter()


def _require_company(company_id: str) -> None:
    if company_id not in companies_store:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")


def _require_google_oauth_tool(tool: str) -> None:
    if not is_google_oauth_tool(tool):
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No OAuth flow for tool: {tool}")


def _callback_url(company_id: str, tool: str) -> str:
    """The redirect/callback URL registered for this flow.

    No real deployed staging/production URL exists yet for this service
    (no Railway/Render config, nothing publicly hosted) -- this is a
    localhost placeholder consistent with this router's URL shape. A real
    Google Cloud OAuth client's redirect URI must point at this same path
    on the real deployed URL once one exists (see the PR description).
    """
    return f"http://localhost:8000/companies/{company_id}/connections/{tool}/oauth/callback"


@router.get("/companies/{company_id}/connections/{tool}/oauth/start")
async def start_oauth(
    company_id: str,
    tool: str,
    user: dict = Depends(require_ainative_user),
) -> RedirectResponse:
    """Redirect the owner to Google's consent screen for a Google-backed
    tool, requesting only that tool's minimal read-only scope. The state
    parameter encodes company_id+tool (CSRF protection + return routing),
    verified again in the callback below.
    """
    _require_company(company_id)
    _require_google_oauth_tool(tool)

    state = encode_state(company_id, tool)
    authorization_url = build_authorization_url(
        tool=tool,
        redirect_uri=_callback_url(company_id, tool),
        state=state,
    )
    return RedirectResponse(authorization_url, status_code=status.HTTP_302_FOUND)


@router.get("/companies/{company_id}/connections/{tool}/oauth/callback")
async def oauth_callback(
    company_id: str,
    tool: str,
    code: str = Query(...),
    state: str = Query(...),
) -> RedirectResponse:
    """Exchange the authorization code for tokens, store them through the
    credential vault, and return the owner to the Connections page.

    Not gated behind require_ainative_user: Google redirects the browser
    here directly (it cannot attach this app's X-API-Key/Bearer header),
    so this route's only trust boundary is the signed state parameter --
    which must decode to this exact company_id+tool pair.
    """
    _require_company(company_id)
    _require_google_oauth_tool(tool)

    try:
        state_company_id, state_tool = decode_state(state)
    except ValueError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid OAuth state")

    if state_company_id != company_id or state_tool != tool:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "OAuth state does not match this company/tool")

    try:
        tokens = await exchange_code_for_tokens(code, redirect_uri=_callback_url(company_id, tool))
    except Exception:  # noqa: BLE001 - any upstream failure is reported as a gateway error
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Google token exchange failed")

    serialized = tokens.model_dump_json()
    encrypted_value = encrypt_value(serialized)
    masked_value = mask_value(tokens.access_token)
    connection_credentials_store[(company_id, tool)] = {
        "tool": tool,
        "encrypted_value": encrypted_value,
        "masked_value": masked_value,
    }

    return RedirectResponse(
        f"{settings.frontend_url}/companies/{company_id}/connections",
        status_code=status.HTTP_302_FOUND,
    )


async def revoke_oauth_credential(company_id: str, tool: str) -> None:
    """Revoke a stored OAuth credential's access at Google, best-effort.

    Called from app/routers/connections.py's delete_connection_key, which
    already checks is_google_oauth_tool(tool) before calling this, for any
    Google-backed tool, before the credential is removed locally. Never
    raises -- a failed upstream revoke (AC: "Disconnecting revokes the
    access" is still attempted every time) must not block the local
    disconnect from completing, which is the one guarantee this app can
    make unilaterally.
    """
    credential = connection_credentials_store.get((company_id, tool))
    if credential is None:
        return

    try:
        data = json.loads(decrypt_value(credential["encrypted_value"]))
    except (ValueError, KeyError):
        return

    token = data.get("refresh_token") or data.get("access_token")
    if token:
        await revoke_token(token)
