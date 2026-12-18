"""In-process investor-access store.

SD-80a scope only: an owner invites an investor (by email) into exactly one
company, and can revoke that access at any time. Mirrors the SD-05
members_store pattern — keyed by company_id so one company's investor list
is isolated from every other company's (row-level security, enforced here
since there is no per-table RLS policy yet; the real Postgres-backed policy
is SD-82a's job, not this story's).

This access model is deliberately the *inverse* of members_store: a member
reads inside their own company by company_id; an investor is an outside
party who should read only the company(ies) that explicitly invited them.
Revoking removes the row entirely rather than soft-deleting + checking a
status flag, matching the AC's "immediately ending the investor's ability to
read that company's data" for this narrow slice. (SD-82a's cross-company RLS
policy and SD-80b's per-section visibility toggle both build on top of this
store without this story needing to anticipate their shape.)
"""

# company_id -> {investor_id: {id, email, invited_by_user_id}}
investors_store: dict[str, dict[str, dict]] = {}


def is_active_investor(company_id: str, email: str) -> bool:
    """True only if `email` currently has a live (non-revoked) invitation
    into this exact company. Used by any endpoint that needs to check an
    investor's access at read time, not just at invite time."""
    roster = investors_store.get(company_id, {})
    return any(inv["email"] == email for inv in roster.values())


def can_read_company(company_id: str, email: str, members_roster: dict) -> bool:
    """SD-81: a company's numbers may be read by a current member OR a
    live invited investor — the two parties SD-80a's invite model was
    built to distinguish between. `members_roster` is that company's
    entry from members_store (caller-supplied so this store does not need
    to import members_store's shape beyond what it is handed).

    This is deliberately re-checked on every call (never cached): an
    investor's access must end immediately on revocation, same guarantee
    as `is_active_investor` itself.
    """
    if any(m["email"] == email for m in members_roster.values()):
        return True
    return is_active_investor(company_id, email)
