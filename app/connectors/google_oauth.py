"""SD-09: Google OAuth — the shared pieces behind the oauth/start and
oauth/callback endpoints in app/routers/oauth_connections.py.

Only Google is a real provider today (per the issue: "start with Google as
the only real provider; this repo doesn't need to support others yet").
Each Google-backed tool (google_analytics, google_ads — SD-88/SD-97, both
still open) gets its own minimal read-only scope below; a tool with no
entry here is not an OAuth tool as far as this module is concerned.

Client id/secret are read from GOOGLE_OAUTH_CLIENT_ID /
GOOGLE_OAUTH_CLIENT_SECRET (app.config.settings) — neither has a real value
yet (no Google Cloud OAuth client has been created for this project). Every
function here is pure/httpx-based so tests can inject settings and mock the
HTTP calls with respx, never requiring a real client id/secret or a real
call to Google.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
from typing import Optional
from urllib.parse import urlencode

import httpx
from pydantic import BaseModel

from app.config import settings

_AUTH_BASE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
_TOKEN_URL = "https://oauth2.googleapis.com/token"
_REVOKE_URL = "https://oauth2.googleapis.com/revoke"
_TIMEOUT_SECONDS = 10.0

#: tool -> minimal read-only Google OAuth scope for that tool (AC: "Only
#: read access is requested"). A tool not listed here has no Google OAuth
#: flow and is not handled by this module.
GOOGLE_OAUTH_SCOPES: dict[str, str] = {
    "google_analytics": "https://www.googleapis.com/auth/analytics.readonly",
    "google_ads": "https://www.googleapis.com/auth/adwords.readonly",
}


def is_google_oauth_tool(tool: str) -> bool:
    """Whether `tool` is one of this repo's Google-OAuth-backed connectors."""
    return tool in GOOGLE_OAUTH_SCOPES


class OAuthTokens(BaseModel):
    """What SD-09 stores through the credential vault for one (company,
    tool) OAuth connection — serialized to JSON and encrypted exactly like
    every other connector's credential (never stored in plaintext)."""

    access_token: str
    refresh_token: Optional[str] = None
    token_type: str = "Bearer"
    scope: str = ""


def _state_secret() -> bytes:
    # Reuses the same encryption secret already required for the
    # credential vault — no new secret to provision just for CSRF state
    # signing.
    return settings.encryption_secret.encode("utf-8")


def encode_state(company_id: str, tool: str) -> str:
    """Build a signed state parameter encoding company_id+tool, so the
    callback knows where to return and a tampered/forged state is rejected
    (CSRF protection, per the issue's design note)."""
    payload = json.dumps({"company_id": company_id, "tool": tool}, separators=(",", ":"))
    payload_b64 = base64.urlsafe_b64encode(payload.encode("utf-8")).decode("ascii")
    signature = hmac.new(_state_secret(), payload_b64.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{payload_b64}.{signature}"


def decode_state(state: str) -> tuple[str, str]:
    """Verify and decode a state parameter built by encode_state.

    Raises ValueError on a missing/malformed/tampered state — callers
    should treat that as a 400, never trust the embedded company_id/tool
    without this check passing first.
    """
    try:
        payload_b64, signature = state.split(".", 1)
    except ValueError as exc:
        raise ValueError("Malformed OAuth state") from exc

    expected_signature = hmac.new(
        _state_secret(), payload_b64.encode("ascii"), hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(signature, expected_signature):
        raise ValueError("OAuth state signature mismatch")

    try:
        payload = json.loads(base64.urlsafe_b64decode(payload_b64.encode("ascii")))
        return payload["company_id"], payload["tool"]
    except (ValueError, KeyError, TypeError) as exc:
        raise ValueError("Malformed OAuth state payload") from exc


def build_authorization_url(tool: str, redirect_uri: str, state: str) -> str:
    """The Google consent-screen URL to redirect the owner to."""
    params = {
        "client_id": settings.google_oauth_client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": GOOGLE_OAUTH_SCOPES[tool],
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
    }
    return f"{_AUTH_BASE_URL}?{urlencode(params)}"


async def exchange_code_for_tokens(code: str, redirect_uri: str) -> OAuthTokens:
    """Exchange an authorization code for access+refresh tokens."""
    async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
        resp = await client.post(
            _TOKEN_URL,
            data={
                "code": code,
                "client_id": settings.google_oauth_client_id,
                "client_secret": settings.google_oauth_client_secret,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
            },
        )
    resp.raise_for_status()
    data = resp.json()
    return OAuthTokens(
        access_token=data["access_token"],
        refresh_token=data.get("refresh_token"),
        token_type=data.get("token_type", "Bearer"),
        scope=data.get("scope", ""),
    )


async def revoke_token(token: str) -> bool:
    """Revoke an access or refresh token via Google's revocation endpoint.

    Returns True if Google reports the token revoked. Never raises on a
    network/HTTP error -- the caller (DELETE /connections/{tool}) still
    removes the locally stored credential either way, but can report
    whether the upstream revoke itself succeeded.
    """
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
            resp = await client.post(_REVOKE_URL, data={"token": token})
        return resp.status_code == 200
    except httpx.HTTPError:
        return False
