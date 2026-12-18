"""In-process company-member store.

SD-05 scope only: give each company its own list of members and roles.
Mirrors the SD-02 companies_store pattern (docs/gap-analysis.md, SD-05 row) —
a real company-scoped, RLS-backed Postgres table lands with SD-04, same as
companies_store. Keyed by company_id so each company's roster is isolated
from every other company's (row-level security, enforced here since there is
no per-table RLS policy yet).
"""

# company_id -> {member_id: {id, user_id, email, role}}
members_store: dict[str, dict[str, dict]] = {}
