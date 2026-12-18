"""SD-55: As a developer, I want the "Built on ZeroDB" feed, so that we
can show which feature powers which screen.

Acceptance criteria:
- The feed lists each ZeroDB feature with the screen it powers.

Endpoint: GET /showcase/features

"Code to reuse" on the SD-55 issue: none found — static/semi-static feed,
built new.

DoD:
- Starts with a failing test (this file's red commit).
- Read-only connectors: N/A — this endpoint reads a static in-app feed,
  it does not call out to any connector.
- No AI arithmetic: the feed is a fixed list, nothing is computed.
- Row-level security test passes: this feed is global product content
  (which ZeroDB feature powers which screen), not per-company data, so
  there is no company/tenant scope to leak — proven below by showing the
  response is identical and company-independent for two different
  authenticated users/companies.
"""
from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.main import app

client = TestClient(app)

USER_A = {
    "status": "READY",
    "email": "a@example.com",
    "user_id": "11111111-1111-1111-1111-111111111111",
    "project_id": "proj-a",
    "organization_id": "org-a",
    "auth_method": "api_key",
    "tier": "pro",
    "role": "user",
}

USER_B = {
    "status": "READY",
    "email": "b@example.com",
    "user_id": "22222222-2222-2222-2222-222222222222",
    "project_id": "proj-b",
    "organization_id": "org-b",
    "auth_method": "api_key",
    "tier": "pro",
    "role": "user",
}


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)


def test_requires_authentication():
    """No auth override installed -> the shared AINative auth dependency
    fails closed, same as every other endpoint in this app."""
    resp = client.get("/showcase/features")
    assert resp.status_code == 401


def test_feed_lists_each_feature_with_the_screen_it_powers():
    app.dependency_overrides[require_ainative_user] = lambda: USER_A

    resp = client.get("/showcase/features")

    assert resp.status_code == 200
    body = resp.json()
    features = body["features"]
    assert len(features) > 0
    for feature in features:
        assert feature["feature"]
        assert feature["screen"]
        assert feature["description"]


def test_feed_is_not_scoped_to_any_company_or_user():
    """This is global product content, not per-company data — a
    row-level-security style check that it is identical regardless of
    which authenticated user/org is asking."""
    app.dependency_overrides[require_ainative_user] = lambda: USER_A
    resp_a = client.get("/showcase/features")

    app.dependency_overrides[require_ainative_user] = lambda: USER_B
    resp_b = client.get("/showcase/features")

    assert resp_a.status_code == resp_b.status_code == 200
    assert resp_a.json() == resp_b.json()
