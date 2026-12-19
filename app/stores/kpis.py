"""In-process headline-KPI goal store, keyed by (company_id, kpi).

SD-19 scope: gave SD-24 ("As a CEO, I want to set a goal on each KPI,
so that status means something") a real place to write a goal later,
without SD-19's response schema changing shape when that landed — same
deliberate in-memory scope as app/stores/companies.py (SD-02) and
app/stores/kpi_history.py (SD-22), ahead of SD-04's real
dedicated-Postgres RLS table.

SD-19 itself never wrote into this store — there was no "set a goal"
endpoint yet, and fabricating a default goal here would have been
exactly the kind of invented number code-quality.md's "never silently
as zero" rule forbids applied to a different field. `goal_for` returned
None for every KPI until SD-24 below landed a writer.

SD-24: `set_goal` is that writer. A goal has exactly one live value per
(company, kpi) — setting it again always replaces the previous value,
never appends a history (unlike kpi_history_store's append-only
readings). Once a goal is set, app/routers/kpis.py's existing
`goal_for` call picks it up on the very next scorecard read, and its
existing `_compute_status` (on_track / behind / unknown) starts
returning a real status instead of always "unknown" — no second status
vocabulary, no change to either router's response shape.
"""
from typing import Dict, Optional, Tuple

#: (company_id, kpi) -> goal value. Empty until a caller sets a goal via
#: PUT /companies/{id}/kpis/{kpi}/goal (SD-24).
kpi_goals_store: Dict[Tuple[str, str], float] = {}


def goal_for(company_id: str, kpi: str) -> Optional[float]:
    """This company's saved goal for one KPI, or None if none has ever
    been set. Scoped strictly by company_id — never reachable via
    another company's id.
    """
    return kpi_goals_store.get((company_id, kpi))


def set_goal(company_id: str, kpi: str, goal: float) -> None:
    """Set or change the goal for this company's KPI (SD-24 AC: "A goal
    can be set and changed"). Always replaces any previous goal for this
    (company, kpi) — a goal has exactly one current value, never a
    history of past goals.
    """
    kpi_goals_store[(company_id, kpi)] = goal
