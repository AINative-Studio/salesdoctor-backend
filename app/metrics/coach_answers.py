"""SD-89 (narrow slice): As a coach, I want an ask-the-coach chat, so that
I can ask why a number moved.

Acceptance criteria (issue #96):
- Answers cite their sources and use the knowledge graph.
- Nothing is invented.

Scope cut (see docs/gap-analysis.md's SD-89 row and Proposed splits, and
the module docstring on app/routers/coach_chat.py for the full
reasoning): this story bundles two independently-gradeable halves —
"why did a KPI move" (answerable today from this repo's own stored KPI
readings) and a Rulebook-grounded coaching half ("what should I do about
it", citing Paul's winning-behavior rules). The Rulebook half depends
transitively on SD-41, which depends on Paul's Rulebook content — content
that `gh issue view 41` and docs/gap-analysis.md both confirm does not
exist anywhere on this machine, re-confirmed against current main before
this story started. Fabricating Rulebook citations to answer the full
story would violate this story's own "nothing is invented" AC, so this
slice ships only the KPI-explanation half as a real, standalone piece.
The Rulebook-grounded half is tracked as explicit follow-up, not silently
absorbed or faked here.

This module is the answer-composition engine only — it knows nothing
about HTTP or storage, same split-engine-from-storage shape as
app/metrics/churn_risk.py and app/metrics/launch_velocity.py. The router
(app/routers/coach_chat.py) reads a company's stored KPI history
(app/stores/kpi_history.py, SD-22's store) and hands it to this pure
function alongside the asked-about KPI name.

"Knowledge graph" grounding, narrowed to what this repo actually has: core's
context_graph/GraphRAG service (core/src/backend/app/api/v1/endpoints/
context_graph.py) answers over an *entity* graph built from ingested text
memories — there is no Sales-Doctor-specific graph of KPI entities fed
into it, and building one is exactly the "build a wrapper that strictly
grounds every response" work the gap analysis flags as gated on content
that does not yet exist (what counts as a citable "entity" for a KPI
answer, and how a Rulebook rule would attach to it). Calling that service
today, with nothing real to traverse, would either return nothing or
require fabricating graph content — both worse than this module's
approach: grounding directly in this company's own stored KPI history,
which is the actual knowledge this codebase holds about "why a number
moved". Each answer is composed strictly from real stored readings, and
every reading used is listed back as an explicit citation (week + value)
so "nothing is invented" is checkable by the caller, not just claimed.

By design (DoD: "No AI arithmetic") this is plain, deterministic Python —
no model call composes the answer text or computes the comparison; the
delta math is the same ported smb-dash comparison
app/routers/kpi_trend.py already uses. Per code-quality.md ("a value that
couldn't be computed shows as missing — never silently as zero"), asking
about a KPI with no stored readings yields an explicit "cannot answer"
response (`answerable=False`), never a fabricated explanation.
"""
from __future__ import annotations

from typing import List, Optional

from pydantic import BaseModel

from app.stores.kpi_history import KpiReading


class Citation(BaseModel):
    """One real stored reading an answer's explanation is grounded in."""

    week_of: str
    value: float


class CoachAnswer(BaseModel):
    """A grounded answer to "why did `kpi` move" for one company, or an
    explicit refusal when there isn't enough real data to answer from.
    """

    kpi: str
    answerable: bool
    message: str
    citations: List[Citation] = []
    absolute_delta: Optional[float] = None
    percent_delta: Optional[float] = None


def _calculate_delta(current: float, previous: float) -> tuple[float, Optional[float]]:
    """Same ported smb-dash `calculateDelta` math as
    app/routers/kpi_trend.py's `_calculate_delta` — percent is None
    (never a divide-by-zero or a fabricated 0) when `previous` is 0.
    """
    absolute = current - previous
    percent = ((current - previous) / abs(previous)) * 100 if previous != 0 else None
    return absolute, percent


def explain_kpi_move(kpi: str, readings: List[KpiReading]) -> CoachAnswer:
    """Compose a grounded "why did this KPI move" answer from a company's
    real stored readings for `kpi`.

    - No readings at all: explicit refusal (`answerable=False`) — there is
      nothing real to cite, so no explanation is offered at all, rather
      than inventing one.
    - Exactly one reading: the value is real, but "moved" needs something
      to compare against; refused for the same reason, with the one real
      reading listed as context so the caller can see what *is* known.
    - Two or more readings: the two most recent are cited and compared
      (same delta math as the trend endpoint), and `message` states the
      real direction and size of the move — never a qualitative guess
      beyond what the cited numbers show.
    """
    if not readings:
        return CoachAnswer(
            kpi=kpi,
            answerable=False,
            message=(
                f"No stored readings exist yet for '{kpi}' on this company, "
                "so there is nothing real to explain this from."
            ),
            citations=[],
        )

    ordered = sorted(readings, key=lambda r: r.week_of)

    if len(ordered) == 1:
        only = ordered[0]
        return CoachAnswer(
            kpi=kpi,
            answerable=False,
            message=(
                f"Only one reading is stored for '{kpi}' "
                f"(week of {only.week_of}: {only.value}), so there is nothing "
                "to compare it against yet."
            ),
            citations=[Citation(week_of=str(only.week_of), value=only.value)],
        )

    previous, current = ordered[-2], ordered[-1]
    absolute, percent = _calculate_delta(current.value, previous.value)

    direction = "up" if absolute > 0 else "down" if absolute < 0 else "unchanged"
    percent_clause = f" ({percent:+.1f}%)" if percent is not None else ""
    message = (
        f"'{kpi}' went {direction} from {previous.value} (week of "
        f"{previous.week_of}) to {current.value} (week of {current.week_of})"
        f"{percent_clause}."
    )

    return CoachAnswer(
        kpi=kpi,
        answerable=True,
        message=message,
        citations=[
            Citation(week_of=str(previous.week_of), value=previous.value),
            Citation(week_of=str(current.week_of), value=current.value),
        ],
        absolute_delta=absolute,
        percent_delta=percent,
    )
