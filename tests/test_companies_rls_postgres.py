"""SD-04: row-level security on the `companies` table, enforced by real
Postgres RLS policies -- not just application-level filtering.

Scope (per the SD-04 issue and docs/gap-analysis.md's sequencing note):
this repo has 33 in-process dict stores in app/stores/*.py. Migrating all
of them to Postgres is out of scope for this 3-point story -- that is a
repo-wide rewrite. This story creates exactly ONE real Postgres table,
`companies` (mirroring app/stores/companies.py's shape), with a real RLS
policy keyed on company identity, and proves the core guarantee at the DB
layer: a session scoped to company A's identity reads zero rows belonging
to company B, even when both rows live in the same table and the query
itself does not filter by company_id.

Runs against a disposable Postgres container (see tests/conftest.py's
`pg_rls` fixture) -- never against the real DATABASE_URL in .env.
"""
from app.db.rls_schema import ensure_companies_table, ensure_companies_rls_policy


def _insert_company(cur, company_id: str, name: str) -> None:
    cur.execute(
        "INSERT INTO companies (id, name, owner_user_id, owner_email) "
        "VALUES (%s, %s, %s, %s);",
        (company_id, name, f"owner-of-{company_id}", f"owner-{company_id}@example.com"),
    )


def _set_tenant(cur, company_id: str | None) -> None:
    """Mirrors how the app scopes a request-scoped connection to one
    tenant: `SET LOCAL app.current_company_id`, read back by the RLS
    policy's `current_setting()` call. A NULL/unset value (company_id=None)
    simulates a connection that never scoped itself -- RLS must deny all
    rows then too, never default-allow."""
    if company_id is None:
        cur.execute("RESET app.current_company_id;")
    else:
        cur.execute("SET LOCAL app.current_company_id = %s;", (company_id,))


def test_rls_enabled_and_policy_present_on_companies_table(pg_conn):
    with pg_conn.cursor() as cur:
        ensure_companies_table(cur)
        ensure_companies_rls_policy(cur)

        cur.execute(
            "SELECT relrowsecurity FROM pg_class WHERE relname = 'companies';"
        )
        assert cur.fetchone()[0] is True

        cur.execute(
            "SELECT polname FROM pg_policy p "
            "JOIN pg_class c ON c.oid = p.polrelid "
            "WHERE c.relname = 'companies';"
        )
        policy_names = {row[0] for row in cur.fetchall()}
        assert "company_isolation" in policy_names


def test_setup_is_idempotent_running_twice_does_not_error(pg_conn):
    with pg_conn.cursor() as cur:
        ensure_companies_table(cur)
        ensure_companies_rls_policy(cur)
        # Second run against the same already-migrated table must be a
        # clean no-op, not a duplicate-object error.
        ensure_companies_table(cur)
        ensure_companies_rls_policy(cur)


def test_company_a_identity_reads_zero_rows_of_company_b(pg_conn):
    """The core SD-04 acceptance guarantee, enforced at the DB layer: a
    session scoped to company A's identity via RLS reads zero rows that
    belong to company B, using a plain unscoped SELECT * -- proving the
    isolation is structural (the policy), not something the query
    happened to get right."""
    with pg_conn.cursor() as cur:
        ensure_companies_table(cur)
        ensure_companies_rls_policy(cur)
        _insert_company(cur, "company-a", "Acme Inc")
        _insert_company(cur, "company-b", "Beta Co")

    # A non-superuser role is what actually exercises the policy -- the
    # table owner / superuser bypasses RLS by default in Postgres, so the
    # test would pass even with a broken policy if run as that role.
    with pg_conn.cursor() as cur:
        cur.execute(
            "DO $$ BEGIN "
            "IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'tenant_app_role') THEN "
            "CREATE ROLE tenant_app_role LOGIN PASSWORD 'tenant_app_role'; "
            "END IF; END $$;"
        )
        cur.execute("GRANT SELECT ON companies TO tenant_app_role;")

    import psycopg2

    tenant_conn = psycopg2.connect(
        "postgresql://tenant_app_role:tenant_app_role@localhost:55432/salesdoctor_test"
    )
    try:
        with tenant_conn.cursor() as cur:
            _set_tenant(cur, "company-a")
            cur.execute("SELECT id FROM companies;")
            rows = {row[0] for row in cur.fetchall()}
    finally:
        tenant_conn.close()

    assert rows == {"company-a"}
    assert "company-b" not in rows


def test_company_b_identity_reads_zero_rows_of_company_a(pg_conn):
    """Same guarantee from the other side, to rule out a policy that
    happens to only work for one particular company id."""
    with pg_conn.cursor() as cur:
        ensure_companies_table(cur)
        ensure_companies_rls_policy(cur)
        _insert_company(cur, "company-a", "Acme Inc")
        _insert_company(cur, "company-b", "Beta Co")

        cur.execute(
            "DO $$ BEGIN "
            "IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'tenant_app_role') THEN "
            "CREATE ROLE tenant_app_role LOGIN PASSWORD 'tenant_app_role'; "
            "END IF; END $$;"
        )
        cur.execute("GRANT SELECT ON companies TO tenant_app_role;")

    import psycopg2

    tenant_conn = psycopg2.connect(
        "postgresql://tenant_app_role:tenant_app_role@localhost:55432/salesdoctor_test"
    )
    try:
        with tenant_conn.cursor() as cur:
            _set_tenant(cur, "company-b")
            cur.execute("SELECT id FROM companies;")
            rows = {row[0] for row in cur.fetchall()}
    finally:
        tenant_conn.close()

    assert rows == {"company-b"}
    assert "company-a" not in rows


def test_unscoped_connection_reads_zero_rows_fail_closed(pg_conn):
    """A connection that never sets app.current_company_id (e.g. a bug
    that skips the tenant-scoping step) must read zero rows -- fail
    closed, never default-allow everything."""
    with pg_conn.cursor() as cur:
        ensure_companies_table(cur)
        ensure_companies_rls_policy(cur)
        _insert_company(cur, "company-a", "Acme Inc")
        _insert_company(cur, "company-b", "Beta Co")

        cur.execute(
            "DO $$ BEGIN "
            "IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'tenant_app_role') THEN "
            "CREATE ROLE tenant_app_role LOGIN PASSWORD 'tenant_app_role'; "
            "END IF; END $$;"
        )
        cur.execute("GRANT SELECT ON companies TO tenant_app_role;")

    import psycopg2

    tenant_conn = psycopg2.connect(
        "postgresql://tenant_app_role:tenant_app_role@localhost:55432/salesdoctor_test"
    )
    try:
        with tenant_conn.cursor() as cur:
            _set_tenant(cur, None)
            cur.execute("SELECT id FROM companies;")
            rows = cur.fetchall()
    finally:
        tenant_conn.close()

    assert rows == []
