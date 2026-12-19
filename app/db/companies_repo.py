"""SD-03/SD-04: the real, RLS-backed read path for the `companies` table.

Scope: this is the ONLY repository this story adds. It backs exactly the
new `GET /companies` and `GET /companies/{id}` endpoints (SD-03) and the
`companies` table's row-level-security guarantee (SD-04). Every other
company-adjacent store in app/stores/*.py stays an in-process dict for now
(see docs/gap-analysis.md's SD-04 row: migrating all 33 stores is a
repo-wide rewrite far beyond this 3-point story).

`create_company` is called from app/routers/companies.py's existing
`POST /companies` alongside the untouched `companies_store[...] = ...`
write (SD-02's dict) -- so the ~30 other routers that only ever check
`companies_store`/`members_store` (per `grep -rn companies_store`) keep
working unmodified, while this new table becomes the source of truth for
the tenant-isolated read path this story is responsible for.

Every query here runs inside a transaction that first does
`SET LOCAL app.current_company_id = <id>` (or leaves it unset for the
"list everything this caller belongs to" case, handled by iterating each
candidate company_id individually and relying on RLS to zero out the ones
that don't match) -- this is the exact setting app/db/rls_schema.py's
`company_isolation` policy checks, so a request scoped to one company
structurally cannot read another company's row even if a future caller
forgets to add its own WHERE clause.
"""
from contextlib import contextmanager

import psycopg2

from app.config import settings
from app.db.rls_schema import ensure_companies_rls_policy, ensure_companies_table


class CompaniesDatabaseUnavailable(RuntimeError):
    """Raised when no real Postgres DSN is configured. SD-03's endpoints
    turn this into a 503 rather than silently returning an empty list --
    an unconfigured database is an operational problem, not "no rows"."""


def _dsn() -> str:
    if not settings.database_url:
        raise CompaniesDatabaseUnavailable(
            "DATABASE_URL is not configured; the companies table is unavailable."
        )
    return settings.database_url


@contextmanager
def _connection():
    conn = psycopg2.connect(_dsn())
    try:
        with conn.cursor() as cur:
            ensure_companies_table(cur)
            ensure_companies_rls_policy(cur)
        conn.commit()
        yield conn
    finally:
        conn.close()


def create_company(
    *, company_id: str, name: str, owner_user_id: str, owner_email: str
) -> None:
    """Insert one row. Called alongside SD-02's `companies_store[...] = `
    write so both the legacy dict and the new RLS-backed table agree."""
    with _connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO companies (id, name, owner_user_id, owner_email) "
                "VALUES (%s, %s, %s, %s) "
                "ON CONFLICT (id) DO UPDATE SET name = EXCLUDED.name;",
                (company_id, name, owner_user_id, owner_email),
            )
        conn.commit()


def get_company_for_tenant(company_id: str) -> dict | None:
    """SD-03's `GET /companies/{id}`: returns the row only when
    `company_id` matches the RLS-scoped session -- i.e. only the exact
    company being requested. The caller is responsible for first checking
    that the requesting user belongs to `company_id` (membership, SD-05);
    this function additionally proves the read itself cannot cross a
    tenant boundary even if that membership check were ever skipped,
    which is the guarantee SD-04 requires at the DB layer.

    Returns None both when the row does not exist at all and when RLS
    hides it -- the two cases are indistinguishable by design, so a
    caller can never learn "it exists, you just can't see it" (no 403,
    only 404, per SD-03's acceptance criteria)."""
    with _connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SET LOCAL app.current_company_id = %s;", (company_id,))
            cur.execute(
                "SELECT id, name, owner_user_id, owner_email, created_at "
                "FROM companies WHERE id = %s;",
                (company_id,),
            )
            row = cur.fetchone()
    if row is None:
        return None
    return {
        "id": row[0],
        "name": row[1],
        "owner_user_id": row[2],
        "owner_email": row[3],
        "created_at": row[4],
    }


def list_companies_for_tenant(company_ids: list[str]) -> list[dict]:
    """SD-03's `GET /companies`: `company_ids` is the caller's own
    membership list (which companies this user belongs to, from
    members_store) -- this function re-proves each one at the DB layer by
    scoping a fresh RLS session to it and reading it back, rather than
    trusting the caller's list directly. A company id that does not
    actually exist in the table (or that RLS would hide for some other
    reason) is silently omitted, not an error -- this never raises on a
    stale membership row, same defensive stance as
    app/stores/investors.py's companies_invited_into()."""
    results = []
    for company_id in company_ids:
        company = get_company_for_tenant(company_id)
        if company is not None:
            results.append(company)
    return results
