"""In-process KPI-goal store, keyed by (company_id, kpi).

SD-24: As a CEO, I want to set a goal on each KPI, so that status means
something.

Same deliberate in-memory scope as app/stores/companies.py (SD-02) and
app/stores/kpi_history.py (SD-22), ahead of SD-04's real dedicated-
Postgres RLS table.

Unlike kpi_history_store (append-only — a past week's reading is never
rewritten), a goal is a single live value per (company, kpi): "a goal
can be set and changed" (SD-24 AC) means this store replaces the
previous goal on every set, it does not keep a goal history.

Status is the other half of the acceptance criteria ("Status is
calculated in code from value and goal") and lives here, next to the
goal, as the one place this comparison is computed — so that when
SD-19 ("A scorecard with six headline KPIs") lands its own status
field, it calls `compute_status` rather than growing a second, parallel
way to decide status. SD-19 was still open (unmerged, no
app/stores/kpis.py in this repo) at the time this landed — confirmed by
reading the issue and the tree directly, not assumed.

Status is never hand-set and never AI-inferred: `compute_status` is a
plain, deterministic comparison of two floats. A caller cannot pass a
status through this store's API at all — there is no parameter for it.
"""
from typing import Dict, Optional, Tuple

KpiGoalKey = Tuple[str, str]  # (company_id, kpi)

#: goal value only — status is never stored, only computed on read, so
#: it can never drift from the current value/goal pair.
kpi_goals_store: Dict[KpiGoalKey, dict] = {}


def set_goal(company_id: str, kpi: str, goal: float) -> None:
    """Set or change the goal for this company's KPI. Always replaces
    any previous goal for this (company, kpi) — a goal has exactly one
    current value, never a history of past goals."""
    kpi_goals_store[(company_id, kpi)] = {"goal": goal}


def get_goal(company_id: str, kpi: str) -> Optional[float]:
    """The current goal for this company's KPI, or None if none has
    been set yet. Scoped strictly by company_id — never reachable via
    another company's id."""
    entry = kpi_goals_store.get((company_id, kpi))
    return entry["goal"] if entry is not None else None


def compute_status(value: Optional[float], goal: Optional[float]) -> Optional[str]:
    """Status computed purely from value vs. goal — never hand-set,
    never AI-inferred (SD-24 AC: "Status is calculated in code from
    value and goal").

    Returns:
        "on_track" if value >= goal (meeting or exceeding the goal
            counts as on track, not missing it),
        "off_track" if value < goal,
        None if either value or goal is missing — a status that cannot
            be computed is shown as missing, never silently as zero or
            a guessed state (code-quality.md's data standard).
    """
    if value is None or goal is None:
        return None
    return "on_track" if value >= goal else "off_track"
