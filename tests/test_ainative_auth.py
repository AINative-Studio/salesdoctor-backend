"""Coverage-hardening for app/auth/ainative_auth.py — the AINative identity
adapter every protected endpoint in this app depends on (see that module's
own docstring). SD-02/SD-06 proved the happy 200 path and the 401
fail-closed path end-to-end through a real router; this file closes the
remaining gaps directly against `_verify` and `require_ainative_user` so
the module itself reaches 100%:

- the 30s TTL cache hit (an already-verified key never re-calls core)
- core's 503 "temporarily unavailable" response surfacing as a retryable
  503, not a 401 (callers must be able to tell "try again" from "rejected")
- any other non-200 from core (e.g. 403) surfacing as 401 invalid-key
- Bearer-token extraction from the Authorization header when no
  X-API-Key header is present

No production code changes — all four gaps were already correct; these
tests exercise the branches that were previously untested.
"""
import time

import httpx
import pytest
from fastapi import HTTPException

from app.auth.ainative_auth import _cache, _verify, require_ainative_user
from app.config import settings


def setup_function():
    _cache.clear()


def teardown_function():
    _cache.clear()


@pytest.mark.asyncio
async def test_verify_hits_the_cache_within_the_ttl_without_calling_core(respx_mock):
    """A key verified once is trusted for the TTL window — core's verify
    endpoint must be called exactly once even when `_verify` runs twice."""
    route = respx_mock.post(settings.ainative_verify_url).mock(
        return_value=httpx.Response(200, json={"email": "a@example.com", "user_id": "u1"})
    )

    first = await _verify("a-real-key")
    second = await _verify("a-real-key")

    assert first == {"email": "a@example.com", "user_id": "u1"}
    assert second == first
    assert route.call_count == 1


@pytest.mark.asyncio
async def test_verify_calls_core_again_once_the_cache_entry_has_expired(respx_mock, monkeypatch):
    """Sanity companion to the cache-hit test: expiry is real, not a cache
    that never invalidates."""
    route = respx_mock.post(settings.ainative_verify_url).mock(
        return_value=httpx.Response(200, json={"email": "a@example.com"})
    )
    await _verify("a-real-key")
    assert route.call_count == 1

    # Advance the monotonic clock the cache keys off of past the TTL.
    real_monotonic = time.monotonic
    monkeypatch.setattr(time, "monotonic", lambda: real_monotonic() + 31)

    await _verify("a-real-key")

    assert route.call_count == 2


@pytest.mark.asyncio
async def test_verify_surfaces_cores_503_as_a_retryable_503_not_a_401(respx_mock):
    """Refs #6052: a transient outage on core's side must be distinguishable
    from an actually-invalid key, so callers know to retry rather than
    treat the caller as unauthenticated."""
    respx_mock.post(settings.ainative_verify_url).mock(
        return_value=httpx.Response(503, json={"detail": "upstream down"})
    )

    with pytest.raises(HTTPException) as exc_info:
        await _verify("some-key")

    assert exc_info.value.status_code == 503
    assert "temporarily unavailable" in exc_info.value.detail


@pytest.mark.asyncio
async def test_verify_rejects_any_other_non_200_as_an_invalid_key(respx_mock):
    """Anything core returns besides 200 (success) or 503 (transient) means
    the key itself was rejected — a 403 from core is surfaced as 401 here,
    never leaked through as a 403 or treated as success."""
    respx_mock.post(settings.ainative_verify_url).mock(
        return_value=httpx.Response(403, json={"detail": "forbidden"})
    )

    with pytest.raises(HTTPException) as exc_info:
        await _verify("a-bad-key")

    assert exc_info.value.status_code == 401
    assert exc_info.value.detail == "Invalid AINative key"


@pytest.mark.asyncio
async def test_require_ainative_user_extracts_the_key_from_a_bearer_header(respx_mock):
    """When no X-API-Key header is sent, a standard `Authorization: Bearer
    <key>` header is accepted and the key after "Bearer " is what gets
    sent on to core — proving the extraction, not just that some key
    reached core."""
    route = respx_mock.post(settings.ainative_verify_url).mock(
        return_value=httpx.Response(200, json={"email": "bearer-user@example.com"})
    )

    result = await require_ainative_user(x_api_key=None, authorization="Bearer the-real-key")

    assert result == {"email": "bearer-user@example.com"}
    sent_request = route.calls.last.request
    assert sent_request.headers["X-API-Key"] == "the-real-key"


@pytest.mark.asyncio
async def test_require_ainative_user_ignores_a_malformed_authorization_header():
    """An Authorization header that isn't "Bearer <token>" (e.g. Basic
    auth, or just garbage) must not be treated as a key — it falls through
    to the missing-key 401, never gets forwarded to core as-is."""
    with pytest.raises(HTTPException) as exc_info:
        await require_ainative_user(x_api_key=None, authorization="Basic dXNlcjpwYXNz")

    assert exc_info.value.status_code == 401
    assert exc_info.value.detail == "Missing AINative key"


@pytest.mark.asyncio
async def test_require_ainative_user_rejects_when_no_credentials_are_supplied_at_all():
    with pytest.raises(HTTPException) as exc_info:
        await require_ainative_user(x_api_key=None, authorization=None)

    assert exc_info.value.status_code == 401
    assert exc_info.value.detail == "Missing AINative key"
