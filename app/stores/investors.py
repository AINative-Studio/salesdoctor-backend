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

SD-82a adds `companies_invited_into`, the cross-company half of that
inversion: given an investor's identity, which companies explicitly invited
them. Narrowed from the original SD-82 (3pts) per docs/gap-analysis.md's
"Proposed splits" section (same precedent as SD-80/80a) — this is the
data-layer policy only. The endpoint that calls it (`GET /portfolio`,
SD-82b) is a separate, dependent story and is not built here.

SD-80b adds `visible_sections` to each investor row: the set of data-area
keys (KPI names today — see app/routers/kpi_trend.py) this investor's
owner has chosen to share, plus `set_visible_sections`/`is_section_visible`
to write and read-time-check it. `visible_sections=None` (the default for
every investor invited before this story, and for one invited with no
explicit toggle call afterward) means "no restriction yet" — unchanged
SD-80a/81 behavior, matching this story's own AC that toggling is the
owner's choice, not a new default-deny that would silently break an
already-invited investor's existing access. Once set to a concrete list,
`is_section_visible` is consulted on every read (never cached from the
PATCH call) — the same live-check discipline `is_active_investor` already
gives revocation.
"""
from app.stores.companies import companies_store

# company_id -> {investor_id: {id, email, invited_by_user_id, visible_sections}}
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


def set_visible_sections(
    company_id: str, investor_id: str, sections: list[str] | None
) -> dict | None:
    """SD-80b: the owner's current choice of which data-area keys this one
    investor may read, for this one company. `sections=None` clears the
    restriction back to "no restriction yet" (full SD-80a/81 access);
    an empty list `[]` is a valid, deliberate "share nothing yet".

    Returns the updated investor row, or None if no such investor exists
    in this company's roster (row-level isolation: an investor_id that
    belongs to a different company is indistinguishable from unknown).
    """
    roster = investors_store.get(company_id, {})
    investor = roster.get(investor_id)
    if investor is None:
        return None
    investor["visible_sections"] = list(sections) if sections is not None else None
    return investor


def is_section_visible(company_id: str, email: str, section: str) -> bool:
    """SD-80b: true if `email`'s current (live, re-checked every call)
    investor row for this company either has no restriction set yet
    (`visible_sections is None`, the SD-80a/81 default) or explicitly
    includes `section`.

    This only narrows an already-granted read — it never grants one on
    its own. A caller who is not a live invited investor for this company
    at all (revoked, or never invited) is out of scope for this function;
    `can_read_company`/`is_active_investor` are what gate that, and are
    expected to have already been checked by the caller.
    """
    roster = investors_store.get(company_id, {})
    for inv in roster.values():
        if inv["email"] != email:
            continue
        visible = inv.get("visible_sections")
        if visible is None:
            return True
        return section in visible
    return False


def companies_invited_into(email: str) -> list[dict]:
    """SD-82a: the row-level security policy for "companies that invited
    me" — every company that has a live (non-revoked) invitation for this
    exact email, and nothing else.

    This is the cross-tenant case the gap analysis flags as the opposite
    of the normal single-tenant model (SD-04): instead of scoping a query
    by one known company_id, this scans every company's investor roster
    and returns only the rows where `email` itself is the match. Two
    investors' identities are the only thing that can ever separate their
    results — company membership, ownership, or any other grant plays no
    part (test_company_member_who_is_not_an_invited_investor_sees_no_portfolio).

    Revocation (deleting the investor row, per SD-80a) is reflected
    immediately: this re-derives the result from `investors_store` on
    every call rather than caching, the same live-check guarantee
    `is_active_investor` and `can_read_company` already give the
    single-company read path.

    A company id referenced by a stale investor row that no longer exists
    in `companies_store` is skipped rather than raising or fabricating a
    placeholder company — defensive, since nothing currently deletes a
    company, but this policy does not assume that invariant holds forever.
    """
    matches = []
    for company_id, roster in investors_store.items():
        if not any(inv["email"] == email for inv in roster.values()):
            continue
        company = companies_store.get(company_id)
        if company is None:
            continue
        matches.append(company)
    return matches
