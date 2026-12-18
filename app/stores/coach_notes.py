"""In-process private coach-notes store.

SD-84: As Paul, I want private coach notes per company, so that my advice
stays mine.

"Code to reuse" on the issue says "Build new. None found. Inverse of
normal RLS (Right Side Capital can read, company explicitly cannot) — same
RLS-novelty risk as SD-82, simpler since it's single-party." Confirmed:
no note-taking store exists anywhere in this repo.

This store is deliberately the *inverse* of every other "numbers" read
path in this codebase. SD-81 proved that a company's KPI numbers are
readable by a current member OR a live invited investor
(`app.stores.investors.can_read_company`) — Paul reads AINative Lab's
numbers exactly as an invited investor on that one company, via SD-80a's
invite mechanism, not through some separate global "coach" identity (see
`app/routers/kpi_trend.py` and `tests/test_kpi_trend_investor_access.py`
for that precedent). A coach note is narrower than that: it must be
readable ONLY by a live invited investor (Right Side Capital / Paul) on
that company, and a company member — even the owner, even the Executive
role that created the company — must be explicitly denied. This is the
true inversion: every other read path in this repo grants members first
and investors second; this one grants investors only and fails closed
for members.

Keyed by company_id so one company's notes are never reachable through
another company's id (row-level security, enforced here the same way
every other in-process store in this repo enforces it, ahead of SD-04's
real dedicated-Postgres RLS policy).
"""

# company_id -> {note_id: {id, company_id, author_email, text}}
coach_notes_store: dict[str, dict[str, dict]] = {}


def can_read_notes(company_id: str, email: str) -> bool:
    """Only a live invited investor (Right Side Capital) may read this
    company's private coach notes. A company member is deliberately NOT
    checked here at all — this is the inversion the story calls for, not
    an oversight. Re-checked live on every call, never cached, same
    guarantee as `is_active_investor` itself: a revoked investor loses
    read access to notes immediately.
    """
    from app.stores.investors import is_active_investor

    return is_active_investor(company_id, email)
