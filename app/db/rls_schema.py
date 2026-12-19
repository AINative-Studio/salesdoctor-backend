"""SD-04: schema setup for the one real Postgres table this story adds.

Scope note (docs/gap-analysis.md's SD-04 row: "may need to land
incrementally... rather than once"): this repo has 33 in-process dict
stores in app/stores/*.py. Migrating all of them to Postgres is explicitly
out of scope for this story. This module creates exactly ONE real table,
`companies` (mirroring app/stores/companies.py's shape: id, name, owner
user id/email), with a real row-level-security policy keyed on company
identity. Every other store stays an in-process dict until its own story
lands RLS for it, same as SD-04's own predecessor stories (SD-05, SD-63)
already documented in their docstrings.

Adapted from core/scripts/sync-production-schema.py's
`ensure_rls_bypass_policy`/`sync_rls_bypass_policy_backfill` pattern
(proven by core/src/backend/tests/test_sync_schema_rls_policy_app_layer_6897.py):
explicit app-layer `CREATE POLICY` DDL via psycopg2, checked for idempotency
against the `pg_policy` catalog table (not the `pg_policies` view -- same
#6880 fix that test file documents). That precedent's own policy is a
`service_role_bypass` (`FOR ALL ... USING (true)`) grant for a trusted
service role; this module's policy is different in kind, not just shape:
it must *restrict* an ordinary tenant-scoped connection to exactly its own
company's rows, keyed off `current_setting('app.current_company_id', true)`
rather than allowing everything. Core's production DB role is documented
as non-superuser, so the event-trigger auto-install path
(`auto_create_rls_policy()` + `CREATE EVENT TRIGGER`) does not work there
either -- this module only uses the explicit, non-superuser-safe path, same
constraint.
"""

_CREATE_TABLE_SQL = """
    CREATE TABLE IF NOT EXISTS companies (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        owner_user_id TEXT NOT NULL,
        owner_email TEXT NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    );
"""

_POLICY_NAME = "company_isolation"


def ensure_companies_table(cursor) -> None:
    """Create the `companies` table if it does not already exist.
    Idempotent: `CREATE TABLE IF NOT EXISTS` is safe to call on every
    startup/sync run, matching core's existing table-creation calls."""
    cursor.execute(_CREATE_TABLE_SQL)


def ensure_companies_rls_policy(cursor) -> None:
    """Enable row-level security on `companies` and create the
    `company_isolation` policy if missing, exactly as
    `ensure_rls_bypass_policy()` idempotently enables-and-checks for its
    own policy. A row is visible only when its `id` matches the calling
    session's `app.current_company_id` setting -- the request-scoped
    connection sets that with `SET LOCAL` before running any query (see
    app/db/tenant_connection.py), so one company's connection structurally
    cannot read another company's row, regardless of what the query itself
    filters for.

    `current_setting(..., true)` (missing_ok=true) returns NULL rather
    than raising when the setting was never set at all -- and `id = NULL`
    is never true in SQL, so an unscoped connection (a bug that skipped
    the tenant-scoping step) fails closed to zero rows rather than
    defaulting to allow-all.
    """
    cursor.execute("ALTER TABLE companies ENABLE ROW LEVEL SECURITY;")
    cursor.execute(
        """
        SELECT EXISTS (
            SELECT 1 FROM pg_policy p
            JOIN pg_class c ON c.oid = p.polrelid
            WHERE c.relname = 'companies' AND p.polname = %s
        );
        """,
        (_POLICY_NAME,),
    )
    (has_policy,) = cursor.fetchone()
    if has_policy:
        return
    cursor.execute(
        f"""
        CREATE POLICY {_POLICY_NAME} ON companies
            USING (id = current_setting('app.current_company_id', true));
        """
    )
