"""SD-79 (#86): As a founder, I want an investor update skill, so that I
can ask for the update in plain words.

AC: "Asking for a monthly update checks that every source is fresh, lists
gaps, then drafts the report."

Narrowed scope (see this story's issue comment for the full account):
the SD-79 issue names two upstream dependencies — SD-72 (report builder,
merged) and SD-20 (formal source/label model: verified/watch/corrected/
missing, still blocked on SD-19's KPI list). SD-20's own blocker is real
and unresolved (confirmed via `gh issue view 22` before starting this
story): there is still no `GET /companies/{id}/kpis` endpoint or KPI
model anywhere in this repo for SD-20 to attach labels to.

But SD-79's own acceptance criteria never mentions SD-20's four-state
label taxonomy by name -- it asks for two narrower, already-buildable
things: "every source is fresh" and "lists gaps". Both are satisfiable
today directly from what SD-72 already saved on every `Report`
(app/stores/reports.py's `ReportFigure`, which already carries
`source`/`pulled_at`/`value` per number):

- "fresh" -- a figure's own `pulled_at` compared against a staleness
  threshold. A figure pulled within the threshold is fresh; one pulled
  longer ago is stale. This reuses the exact timestamp SD-72 already
  stamps on every figure -- no new source/label model is needed to ask
  "how long ago was this pulled".
- "gaps" -- a figure with no saved reading at all (`value is None`,
  SD-72's own existing "missing source shows as missing" convention,
  per code-quality.md) is a gap. This is the same missing-figure case
  SD-72's download endpoint already renders as the literal string
  "missing" -- this module just surfaces it as a named list instead.

This is deliberately narrower than SD-20's eventual four-state label
(verified/watch/corrected/missing) -- that distinction (e.g. "verified"
vs. "watch") cannot be built honestly without SD-19/SD-20 first, and
this module does not invent it. "Fresh/stale" and "gap/no gap" are
coarser, two-state checks this repo's existing data already supports.

"then drafts the report" reuses SD-73/SD-74's existing
`app.stores.report_edits.draft_commentary` unchanged -- same
number-locking mechanism (every figure represented to the model only by
an opaque placeholder token, resolved back to the exact stored value
afterward, a tampering reply rejected rather than served). Staleness and
gaps are reported *alongside* the draft, not used to block it: the AC
reads "checks ... lists gaps, then drafts" as one flow, not "drafts only
if clean" -- a founder asking for this month's update still gets a
draft built from whatever real, if incomplete or stale, figures this
company actually has, with the gaps/staleness surfaced so they know
what's missing.

DoD:
- Read-only connectors: this module never calls a connector; it reads
  this company's own already-saved `reports_store` (SD-72) and drafts
  via the existing chat-completions call (SD-73), same as
  app/stores/report_edits.py.
- No AI arithmetic: freshness and gap checks are plain Python comparisons
  against stored timestamps/values -- no model call touches a number.
  The draft itself inherits SD-73/SD-74's existing structural
  enforcement unchanged.
- Row-level security: scoped strictly by (company_id, report_id), same
  pattern as `get_report` -- a report id belonging to a different
  company is indistinguishable from an unknown one.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import List

from pydantic import BaseModel

from app.stores.report_edits import draft_commentary
from app.stores.reports import Report

#: How long ago a figure's `pulled_at` can be before it's reported as
#: stale rather than fresh. A monthly update is the natural cadence this
#: story drafts for (AC: "Asking for a monthly update"), so one week is
#: a deliberately tighter bar than that -- a source that hasn't synced
#: in over a week is worth surfacing before the month's numbers are
#: drafted, not silently treated as current.
STALE_AFTER = timedelta(days=7)


class InvestorUpdate(BaseModel):
    """The result of asking for one report's investor update: which
    figures are missing entirely (gaps), which are present but stale,
    and the drafted commentary itself.
    """

    report_id: str
    gaps: List[str]
    stale_sources: List[str]
    drafted: bool
    commentary: str | None = None


def _is_stale(pulled_at: datetime | None, *, now: datetime) -> bool:
    """A figure with no `pulled_at` at all is a gap (handled separately,
    never double-counted as stale too) -- this only classifies a figure
    that *was* pulled, by how long ago.
    """
    if pulled_at is None:
        return False
    return now - pulled_at > STALE_AFTER


def check_freshness(report: Report, *, now: datetime | None = None) -> tuple[List[str], List[str]]:
    """Every figure on `report`, split into gaps (no saved reading at
    all -- SD-72's existing `value is None` convention) and stale
    sources (a saved reading whose `pulled_at` is older than
    `STALE_AFTER`). A figure can be a gap or stale, never both -- a
    never-pulled figure has nothing to date.
    """
    now = now or datetime.now(timezone.utc)
    gaps: List[str] = []
    stale: List[str] = []
    for figure in report.figures:
        if figure.value is None:
            gaps.append(figure.kpi)
        elif _is_stale(figure.pulled_at, now=now):
            stale.append(figure.kpi)
    return gaps, stale


async def build_investor_update(report: Report, *, now: datetime | None = None) -> InvestorUpdate:
    """Check freshness, list gaps, then draft the report (this story's
    AC, verbatim) -- gaps/staleness are surfaced alongside the draft,
    never used to block it, so a founder asking for this month's update
    always gets a draft built from whatever real figures this company
    actually has.

    Drafting reuses SD-73/SD-74's `draft_commentary` unchanged: the
    model only ever sees locked placeholder tokens for this report's
    real figures, never a raw number, and a reply that drops a
    placeholder in favor of a free-typed number is rejected rather than
    served (propagates as `ValueError`, same as `draft_commentary`
    itself -- the router layer turns that into the same 422 SD-73/74
    already use).
    """
    gaps, stale_sources = check_freshness(report, now=now)

    edit = await draft_commentary(
        report,
        "Draft this month's investor update from the figures above.",
    )

    return InvestorUpdate(
        report_id=report.id,
        gaps=gaps,
        stale_sources=stale_sources,
        drafted=True,
        commentary=edit.commentary,
    )
