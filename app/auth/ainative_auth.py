"""AINative unified-app auth adapter. Refs #6005 / #77.

Copied from the AINative Unified App Auth Standard
(core `docs/architecture/AINATIVE_UNIFIED_APP_AUTH.md`, section 2a) per
AINATIVE-STUDIO/salesdoctor-backend#4 (SD-02). Every AINative app
authenticates AINative identity by calling core's verify endpoint. This
module is the ONLY place this app talks to AINative identity — do not add a
local JWT secret or a per-app user table for AINative users.
"""
import time

import httpx
from fastapi import Header, HTTPException, status

from app.config import settings

_VERIFY_TTL_SECONDS = 30
_cache: dict[str, tuple[float, dict]] = {}


async def _verify(key: str) -> dict:
    now = time.monotonic()
    hit = _cache.get(key)
    if hit and now - hit[0] < _VERIFY_TTL_SECONDS:
        return hit[1]
    async with httpx.AsyncClient(timeout=5.0) as client:
        resp = await client.post(settings.ainative_verify_url, headers={"X-API-Key": key})
    if resp.status_code == status.HTTP_503_SERVICE_UNAVAILABLE:
        # Transient (Refs #6052) — surface as retryable, do NOT treat as invalid.
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "AINative auth temporarily unavailable")
    if resp.status_code != 200:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid AINative key")
    data = resp.json()
    _cache[key] = (now, data)
    return data


async def require_ainative_user(
    x_api_key: str | None = Header(None, alias="X-API-Key"),
    authorization: str | None = Header(None),
) -> dict:
    """FastAPI dependency: resolves the AINative identity or fails closed (401)."""
    key = x_api_key
    if not key and authorization and authorization.startswith("Bearer "):
        key = authorization[7:]
    if not key:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing AINative key")
    return await _verify(key)  # dict with email, user_id, tier, capabilities, …
