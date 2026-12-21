"""SD-09: As an owner, I want to sign in with OAuth for tools that use it,
so that I don't handle keys for Google tools.

Acceptance criteria under test:
- The OAuth sign-in completes and returns the owner to the Connections
  page.
- Only read access is requested.
- Disconnecting revokes the access.

Endpoints:
- GET    /companies/{id}/connections/{tool}/oauth/start
- GET    /companies/{id}/connections/{tool}/oauth/callback
- DELETE /companies/{id}/connections/{tool}               (extended: also
  revokes upstream for an OAuth-backed tool)
"""
import json
import uuid
from urllib.parse import parse_qs, urlparse

import httpx
import respx
from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.config import settings
from app.connectors.google_oauth import encode_state
from app.credential_vault import decrypt_value
from app.main import app
from app.stores.companies import companies_store
from app.stores.connection_credentials import connection_credentials_store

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
    connection_credentials_store.clear()
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    connection_credentials_store.clear()


def _create_company(name: str = "Acme Inc") -> str:
    resp = client.post("/companies", json={"name": name})
    return resp.json()["id"]


# ---------------------------------------------------------------------
# GET /companies/{id}/connections/{tool}/oauth/start
# ---------------------------------------------------------------------


def test_oauth_start_unknown_company_returns_404():
    resp = client.get(
        f"/companies/{uuid.uuid4()}/connections/google_analytics/oauth/start",
        follow_redirects=False,
    )
    assert resp.status_code == 404


def test_oauth_start_non_oauth_tool_returns_404():
    """A tool with no Google OAuth flow (e.g. a plain API-key connector
    like hubspot) has no oauth/start route to dispatch to."""
    company_id = _create_company()
    resp = client.get(
        f"/companies/{company_id}/connections/hubspot/oauth/start",
        follow_redirects=False,
    )
    assert resp.status_code == 404


def test_oauth_start_redirects_to_google_with_readonly_scope_and_signed_state():
    company_id = _create_company()
    resp = client.get(
        f"/companies/{company_id}/connections/google_analytics/oauth/start",
        follow_redirects=False,
    )

    assert resp.status_code in (302, 307)
    location = resp.headers["location"]
    parsed = urlparse(location)
    assert parsed.netloc == "accounts.google.com"

    query = parse_qs(parsed.query)
    # AC: "Only read access is requested."
    assert query["scope"][0] == "https://www.googleapis.com/auth/analytics.readonly"
    assert query["response_type"][0] == "code"
    assert "state" in query

    from app.connectors.google_oauth import decode_state

    decoded_company_id, decoded_tool = decode_state(query["state"][0])
    assert decoded_company_id == company_id
    assert decoded_tool == "google_analytics"


def test_oauth_start_requires_authentication():
    company_id = _create_company()
    app.dependency_overrides.pop(require_ainative_user, None)
    resp = client.get(
        f"/companies/{company_id}/connections/google_analytics/oauth/start",
        follow_redirects=False,
    )
    assert resp.status_code == 401


# ---------------------------------------------------------------------
# GET /companies/{id}/connections/{tool}/oauth/callback
# ---------------------------------------------------------------------


@respx.mock
def test_oauth_callback_exchanges_code_stores_tokens_and_redirects_to_connections_page():
    company_id = _create_company()
    state = encode_state(company_id, "google_analytics")

    token_route = respx.post("https://oauth2.googleapis.com/token").mock(
        return_value=httpx.Response(
            200,
            json={
                "access_token": "ya29.fake-access-token",
                "refresh_token": "1//fake-refresh-token",
                "token_type": "Bearer",
                "expires_in": 3599,
                "scope": "https://www.googleapis.com/auth/analytics.readonly",
            },
        )
    )

    resp = client.get(
        f"/companies/{company_id}/connections/google_analytics/oauth/callback",
        params={"code": "fake-auth-code", "state": state},
        follow_redirects=False,
    )

    assert token_route.called
    # AC: "The OAuth sign-in completes and returns the owner to the
    # Connections page."
    assert resp.status_code in (302, 307)
    assert resp.headers["location"].startswith(settings.frontend_url)

    stored = connection_credentials_store[(company_id, "google_analytics")]
    # Never stored in plaintext -- only through the credential vault.
    assert "fake-access-token" not in stored["encrypted_value"]
    assert "fake-refresh-token" not in stored["encrypted_value"]

    decrypted = json.loads(decrypt_value(stored["encrypted_value"]))
    assert decrypted["access_token"] == "ya29.fake-access-token"
    assert decrypted["refresh_token"] == "1//fake-refresh-token"


def test_oauth_callback_rejects_tampered_state():
    company_id = _create_company()
    tampered_state = encode_state(company_id, "google_analytics") + "tampered"

    resp = client.get(
        f"/companies/{company_id}/connections/google_analytics/oauth/callback",
        params={"code": "fake-auth-code", "state": tampered_state},
        follow_redirects=False,
    )
    assert resp.status_code == 400


def test_oauth_callback_rejects_state_for_a_different_company():
    """CSRF / cross-tenant protection: a state signed for company A must
    never be accepted on company B's callback URL."""
    company_a = _create_company("Company A")
    company_b = _create_company("Company B")
    state_for_a = encode_state(company_a, "google_analytics")

    resp = client.get(
        f"/companies/{company_b}/connections/google_analytics/oauth/callback",
        params={"code": "fake-auth-code", "state": state_for_a},
        follow_redirects=False,
    )
    assert resp.status_code == 400


@respx.mock
def test_oauth_callback_propagates_token_exchange_failure():
    company_id = _create_company()
    state = encode_state(company_id, "google_analytics")

    respx.post("https://oauth2.googleapis.com/token").mock(
        return_value=httpx.Response(400, json={"error": "invalid_grant"})
    )

    resp = client.get(
        f"/companies/{company_id}/connections/google_analytics/oauth/callback",
        params={"code": "bad-code", "state": state},
        follow_redirects=False,
    )
    assert resp.status_code == 502
    assert (company_id, "google_analytics") not in connection_credentials_store


# ---------------------------------------------------------------------
# DELETE /companies/{id}/connections/{tool} -- revocation on disconnect
# ---------------------------------------------------------------------


@respx.mock
def test_disconnect_oauth_tool_revokes_upstream_access():
    """AC: Disconnecting revokes the access."""
    company_id = _create_company()
    state = encode_state(company_id, "google_analytics")

    respx.post("https://oauth2.googleapis.com/token").mock(
        return_value=httpx.Response(
            200,
            json={
                "access_token": "ya29.fake-access-token",
                "refresh_token": "1//fake-refresh-token",
                "token_type": "Bearer",
            },
        )
    )
    client.get(
        f"/companies/{company_id}/connections/google_analytics/oauth/callback",
        params={"code": "fake-auth-code", "state": state},
        follow_redirects=False,
    )
    assert (company_id, "google_analytics") in connection_credentials_store

    revoke_route = respx.post("https://oauth2.googleapis.com/revoke").mock(
        return_value=httpx.Response(200)
    )

    resp = client.delete(f"/companies/{company_id}/connections/google_analytics")

    assert resp.status_code == 200
    assert revoke_route.called
    revoked_token = parse_qs(revoke_route.calls.last.request.content.decode())["token"][0]
    assert revoked_token == "1//fake-refresh-token"
    assert (company_id, "google_analytics") not in connection_credentials_store


@respx.mock
def test_disconnect_oauth_tool_still_deletes_local_credential_if_revoke_call_fails():
    """Revocation is best-effort against Google, but the local credential
    must never be left behind just because the upstream call failed --
    otherwise disconnect would silently not disconnect."""
    company_id = _create_company()
    state = encode_state(company_id, "google_analytics")

    respx.post("https://oauth2.googleapis.com/token").mock(
        return_value=httpx.Response(
            200,
            json={"access_token": "ya29.fake-access-token", "refresh_token": "1//fake-refresh-token"},
        )
    )
    client.get(
        f"/companies/{company_id}/connections/google_analytics/oauth/callback",
        params={"code": "fake-auth-code", "state": state},
        follow_redirects=False,
    )

    respx.post("https://oauth2.googleapis.com/revoke").mock(
        return_value=httpx.Response(400)
    )

    resp = client.delete(f"/companies/{company_id}/connections/google_analytics")

    assert resp.status_code == 200
    assert (company_id, "google_analytics") not in connection_credentials_store


def test_disconnect_non_oauth_tool_does_not_call_revoke():
    """A plain API-key connector (e.g. hubspot) has no upstream OAuth
    token to revoke -- disconnecting it must not attempt a Google call."""
    company_id = _create_company()
    connection_credentials_store[(company_id, "hubspot")] = {
        "tool": "hubspot",
        "encrypted_value": "irrelevant",
        "masked_value": "abc****wxyz",
    }

    with respx.mock:
        resp = client.delete(f"/companies/{company_id}/connections/hubspot")
        assert resp.status_code == 200
        assert len(respx.calls) == 0


def test_revoke_oauth_credential_is_a_noop_when_nothing_is_stored():
    """Direct unit coverage of the helper's early-return guard -- the
    DELETE route itself never has a stored credential to miss in this
    way (it 404s first), but the helper stays defensive on its own."""
    import asyncio

    from app.routers.oauth_connections import revoke_oauth_credential

    company_id = _create_company()
    with respx.mock:
        asyncio.run(revoke_oauth_credential(company_id, "google_analytics"))
    assert (company_id, "google_analytics") not in connection_credentials_store


def test_revoke_oauth_credential_is_a_noop_when_stored_value_is_not_valid_oauth_json():
    """A corrupted/foreign stored value must never crash the disconnect
    flow -- it is treated as nothing to revoke."""
    import asyncio

    from app.credential_vault import encrypt_value
    from app.routers.oauth_connections import revoke_oauth_credential

    company_id = _create_company()
    connection_credentials_store[(company_id, "google_analytics")] = {
        "tool": "google_analytics",
        "encrypted_value": encrypt_value("not valid json"),
        "masked_value": "abc****wxyz",
    }

    with respx.mock:
        asyncio.run(revoke_oauth_credential(company_id, "google_analytics"))
        assert len(respx.calls) == 0


def test_disconnect_oauth_tool_row_level_security():
    """One company's OAuth connection can never be disconnected/revoked
    through another company's id."""
    company_a = _create_company("Company A")
    company_b = _create_company("Company B")
    state = encode_state(company_a, "google_analytics")

    with respx.mock:
        respx.post("https://oauth2.googleapis.com/token").mock(
            return_value=httpx.Response(
                200,
                json={"access_token": "ya29.fake", "refresh_token": "1//fake"},
            )
        )
        client.get(
            f"/companies/{company_a}/connections/google_analytics/oauth/callback",
            params={"code": "fake-auth-code", "state": state},
            follow_redirects=False,
        )

    resp = client.delete(f"/companies/{company_b}/connections/google_analytics")
    assert resp.status_code == 404
    # Company A's credential is untouched by Company B's attempt.
    assert (company_a, "google_analytics") in connection_credentials_store
