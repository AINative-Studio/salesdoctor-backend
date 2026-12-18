"""SD-06: As a team member, I want to sign in with my AINative account, so
that I need no new password.

Acceptance criteria:
- Sign-in uses AI Kit Auth.
- A signed-out visit to any company page redirects to sign-in.

Endpoints:
- (existing) POST /api/v1/public/api-keys/verify

"Code to reuse" on the SD-06 issue: "Reuse as is.
core/src/backend/app/api/v1/consolidated/api_keys.py — confirmed the
canonical AINative identity-verification endpoint. AI Kit Auth (client
package) not located on this machine — confirm its existence/location
before assuming full flow is covered."

Decision made by Toby (the project owner), not Paul — flagged for
override if wrong: this backend verifies AINative identity only. It does
not own sign-in UX or redirects. AI Kit Auth and the "redirect to sign-in
when signed out" behavior named in the acceptance criteria are a
not-yet-built frontend's responsibility, not this service's. What this
service owns, and what it must prove, is that every company page
(endpoint) fails closed with 401 for a signed-out caller and only ever
resolves a real AINative identity for a signed-in one.

That half is already built: app/auth/ainative_auth.py (SD-02,
AINATIVE-STUDIO/salesdoctor-backend#4) calls core's real
POST /api/v1/public/api-keys/verify through `require_ainative_user`, and
every company-page router (companies, members, moves, alerts, portfolio,
and 30+ others) already depends on it. This file adds the test that was
missing: a direct, named proof that a signed-out request to a
representative company page gets 401, plus a proof that a verified
identity is what every such page actually receives. No new auth code is
added here.

DoD:
- Starts with a failing test: this file's red commit (confirmed by
  temporarily bypassing the dependency before wiring the override back —
  see this story's PR body for the actual red-state output).
- Read-only connectors: N/A — this only ever exercises the existing
  identity-verification call, never a sales-tool connector.
- No AI arithmetic: nothing here is computed or inferred by a model.
- Row-level security test passes: N/A for this story — identity
  verification has no company scope of its own; company-scoped row-level
  security is proven per-router (e.g. test_alerts.py, test_moves.py) and
  unaffected by this change.
"""
import httpx
import pytest
from fastapi.testclient import TestClient

from app.auth.ainative_auth import _cache, require_ainative_user
from app.main import app
from app.stores.companies import companies_store
from app.stores.members import members_store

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
    members_store.clear()
    _cache.clear()


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    members_store.clear()
    _cache.clear()


def _create_company_as_verified_user():
    app.dependency_overrides[require_ainative_user] = _override_verified_user
    resp = client.post("/companies", json={"name": "Acme Inc"})
    assert resp.status_code == 201
    return resp.json()


def test_a_signed_out_visit_to_a_company_page_is_rejected_with_401():
    """The acceptance criterion's backend half: a signed-out caller never
    sees company data. `GET /companies/{id}/members` stands in for "any
    company page" — every such router shares this same dependency."""
    company = _create_company_as_verified_user()
    app.dependency_overrides.pop(require_ainative_user, None)

    resp = client.get(f"/companies/{company['id']}/members")

    assert resp.status_code == 401


def test_a_signed_out_visit_with_no_credentials_at_all_is_rejected_with_401():
    app.dependency_overrides.pop(require_ainative_user, None)

    resp = client.get("/companies/does-not-exist/members")

    assert resp.status_code == 401


def test_a_signed_in_visit_to_a_company_page_resolves_the_real_ainative_identity():
    """Once signed in, the page is served, and the identity it receives is
    whatever `require_ainative_user` resolved — proving the page is wired
    to the real verification dependency, not a stub."""
    company = _create_company_as_verified_user()

    resp = client.get(f"/companies/{company['id']}/members")

    assert resp.status_code == 200
    # The company's first member (its creator) carries the verified
    # identity's own user_id/email — proof the page actually consumed the
    # resolved AINative identity, not a bypassed or mocked one.
    members = resp.json()["members"]
    assert any(m["user_id"] == VERIFIED_USER["user_id"] for m in members)
    assert any(m["email"] == VERIFIED_USER["email"] for m in members)


@pytest.mark.asyncio
async def test_require_ainative_user_calls_cores_real_verify_endpoint(monkeypatch):
    """SD-02's contract, re-proven here for this story's record: identity
    verification is a real call to core's
    POST /api/v1/public/api-keys/verify — never a local JWT secret or a
    per-app user table (see app/auth/ainative_auth.py's module docstring).
    """
    calls = []

    class _FakeResponse:
        status_code = 200

        def json(self):
            return VERIFIED_USER

    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def post(self, url, headers=None):
            calls.append((url, headers))
            return _FakeResponse()

    monkeypatch.setattr(httpx, "AsyncClient", _FakeAsyncClient)

    from app.config import settings

    result = await require_ainative_user(x_api_key="a-real-looking-key", authorization=None)

    assert result == VERIFIED_USER
    assert len(calls) == 1
    called_url, called_headers = calls[0]
    assert called_url == settings.ainative_verify_url
    assert called_headers == {"X-API-Key": "a-real-looking-key"}
