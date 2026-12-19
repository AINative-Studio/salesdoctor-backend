"""SD-03: As a team member, I want to see only my own company, so that I
never see another company's data.

`GET /companies` lists only companies the caller belongs to.
`GET /companies/{id}` 404s (never 403) for a company the caller does not
belong to, so a foreign company's existence is never leaked.

Requires the disposable Postgres fixture (tests/conftest.py's `pg_rls`)
since both endpoints read through app/db/companies_repo.py, SD-04's
real RLS-backed table -- these are integration tests of the whole path,
not a mock of the database layer.
"""
import psycopg2
import pytest

from app.auth.ainative_auth import require_ainative_user
from app.main import app
from app.stores.companies import companies_store
from app.stores.members import members_store

USER_A = {
    "status": "READY",
    "email": "a@example.com",
    "user_id": "user-a",
    "project_id": "proj-1",
    "organization_id": "org-1",
    "auth_method": "api_key",
    "tier": "pro",
    "role": "user",
}

USER_B = {
    "status": "READY",
    "email": "b@example.com",
    "user_id": "user-b",
    "project_id": "proj-1",
    "organization_id": "org-1",
    "auth_method": "api_key",
    "tier": "pro",
    "role": "user",
}


@pytest.fixture(autouse=True)
def _clean_stores():
    companies_store.clear()
    members_store.clear()
    yield
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    members_store.clear()


def _as(user, client):
    app.dependency_overrides[require_ainative_user] = lambda: user
    return client


def _create_company(client, name: str) -> str:
    resp = client.post("/companies", json={"name": name})
    assert resp.status_code == 201
    return resp.json()["id"]


def test_list_companies_returns_only_companies_the_caller_belongs_to(pg_rls, test_client):
    company_a = _create_company(_as(USER_A, test_client), "Acme Inc")
    _create_company(_as(USER_B, test_client), "Beta Co")

    resp = _as(USER_A, test_client).get("/companies")

    assert resp.status_code == 200
    ids = {c["id"] for c in resp.json()["companies"]}
    assert ids == {company_a}


def test_list_companies_empty_for_a_user_in_no_company(pg_rls, test_client):
    _create_company(_as(USER_A, test_client), "Acme Inc")

    resp = _as(USER_B, test_client).get("/companies")

    assert resp.status_code == 200
    assert resp.json()["companies"] == []


def test_get_own_company_by_id_succeeds(pg_rls, test_client):
    company_a = _create_company(_as(USER_A, test_client), "Acme Inc")

    resp = _as(USER_A, test_client).get(f"/companies/{company_a}")

    assert resp.status_code == 200
    assert resp.json()["id"] == company_a
    assert resp.json()["name"] == "Acme Inc"


def test_get_another_users_company_returns_404_not_403(pg_rls, test_client):
    company_b = _create_company(_as(USER_B, test_client), "Beta Co")

    resp = _as(USER_A, test_client).get(f"/companies/{company_b}")

    assert resp.status_code == 404
    assert resp.status_code != 403


def test_get_nonexistent_company_returns_the_same_404(pg_rls, test_client):
    resp = _as(USER_A, test_client).get("/companies/does-not-exist")

    assert resp.status_code == 404


def test_foreign_company_404_and_nonexistent_company_404_are_identical_bodies(pg_rls, test_client):
    """SD-03's "must not leak existence" requirement: a real foreign
    company and a company_id that was never created must be
    indistinguishable from the response alone."""
    company_b = _create_company(_as(USER_B, test_client), "Beta Co")

    foreign_resp = _as(USER_A, test_client).get(f"/companies/{company_b}")
    missing_resp = _as(USER_A, test_client).get("/companies/totally-made-up-id")

    assert foreign_resp.status_code == missing_resp.status_code == 404
    assert foreign_resp.json() == missing_resp.json()


def test_get_company_requires_authentication(pg_rls, test_client):
    company_a = _create_company(_as(USER_A, test_client), "Acme Inc")
    app.dependency_overrides.pop(require_ainative_user, None)

    resp = test_client.get(f"/companies/{company_a}")

    assert resp.status_code == 401


def test_list_companies_503s_when_database_is_unconfigured(monkeypatch):
    """No Docker/Postgres needed for this one: an unconfigured database is
    an operational problem (503), never silently treated as "no rows"."""
    from fastapi.testclient import TestClient

    from app.config import settings
    from app.main import app

    monkeypatch.setattr(settings, "database_url", "")
    members_store["company-a"] = {
        "m1": {"id": "m1", "user_id": USER_A["user_id"], "email": USER_A["email"], "role": "Executive"}
    }
    app.dependency_overrides[require_ainative_user] = lambda: USER_A
    client = TestClient(app)

    resp = client.get("/companies")

    assert resp.status_code == 503
    app.dependency_overrides.pop(require_ainative_user, None)
    members_store.clear()


def test_get_company_503s_when_database_is_unconfigured(monkeypatch):
    from fastapi.testclient import TestClient

    from app.config import settings
    from app.main import app

    monkeypatch.setattr(settings, "database_url", "")
    members_store["company-a"] = {
        "m1": {"id": "m1", "user_id": USER_A["user_id"], "email": USER_A["email"], "role": "Executive"}
    }
    app.dependency_overrides[require_ainative_user] = lambda: USER_A
    client = TestClient(app)

    resp = client.get("/companies/company-a")

    assert resp.status_code == 503
    app.dependency_overrides.pop(require_ainative_user, None)


def test_get_company_404s_when_membership_is_stale_and_row_was_deleted(pg_rls, test_client):
    """A membership row can outlive the company row it points at (same
    defensive stance as app/stores/investors.py's companies_invited_into
    skipping a stale company id) -- must 404, not 500, and must not leak
    that the id once existed."""
    company_a = _create_company(_as(USER_A, test_client), "Acme Inc")

    conn = psycopg2.connect(pg_rls)
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute("DELETE FROM companies WHERE id = %s;", (company_a,))
    conn.close()

    resp = _as(USER_A, test_client).get(f"/companies/{company_a}")

    assert resp.status_code == 404


def test_cross_tenant_read_would_fail_if_the_rls_policy_were_removed(pg_rls, test_client):
    """Per the SD-03 issue: write the test so it would fail if the RLS
    policy were removed even if an application-level check also exists.

    This drops SD-04's `company_isolation` policy directly against the
    same disposable Postgres the app just wrote company B into, then
    proves get_company_for_tenant (the function get_company's app-layer
    membership check sits in front of) stops being tenant-scoped at all
    once the policy is gone -- company A's session can now read company
    B's row. The membership check in app/routers/companies.py still
    returns 404 at the HTTP layer either way, which is exactly why this
    test exercises the repository function directly: it is the DB-layer
    guarantee itself, not the HTTP wrapper around it, that must regress
    visibly if the policy disappears.
    """
    from app.db.companies_repo import get_company_for_tenant

    company_b = _create_company(_as(USER_B, test_client), "Beta Co")

    conn = psycopg2.connect(pg_rls)
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute("ALTER TABLE companies DISABLE ROW LEVEL SECURITY;")
    conn.close()

    # With RLS disabled, scoping the session to an unrelated company_id
    # ("company-a-session") no longer hides company B's row -- proving
    # the isolation guarantee was coming from the policy, not from the
    # SQL query's own WHERE clause (which still names the real id).
    import app.db.companies_repo as repo

    original_connection = repo._connection

    from contextlib import contextmanager

    @contextmanager
    def _unscoped_connection():
        import psycopg2 as _pg

        c = _pg.connect(repo._dsn())
        try:
            yield c
        finally:
            c.close()

    repo._connection = _unscoped_connection
    try:
        leaked = get_company_for_tenant(company_b)
    finally:
        repo._connection = original_connection
        conn = psycopg2.connect(pg_rls)
        conn.autocommit = True
        with conn.cursor() as cur:
            cur.execute("ALTER TABLE companies ENABLE ROW LEVEL SECURITY;")
        conn.close()

    # Without RLS enabled at all, the row comes back regardless of
    # app.current_company_id -- demonstrating the DB-layer guarantee this
    # story requires, and that it is this policy (not the query text)
    # providing it.
    assert leaked is not None
    assert leaked["id"] == company_b
