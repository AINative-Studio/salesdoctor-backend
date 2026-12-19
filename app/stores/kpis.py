"""In-process headline-KPI goal store, keyed by (company_id, kpi).

SD-19 scope only: give SD-24 ("As a CEO, I want to set a goal on each
KPI, so that status means something") a real place to write a goal
later, without this story's response schema changing shape when that
lands — same deliberate in-memory scope as app/stores/companies.py
(SD-02) and app/stores/kpi_history.py (SD-22), ahead of SD-04's real
dedicated-Postgres RLS table.

SD-19 itself never writes into this store — there is no "set a goal"
endpoint yet, and fabricating a default goal here would be exactly the
kind of invented number code-quality.md's "never silently as zero" rule
forbids applied to a different field. `goal_for` always returns None
today; it exists so app/routers/kpis.py has one stable call to make, and
so SD-24's future `set_goal` only needs to populate this same store
rather than requiring a schema change on the KPI response.
"""
from typing import Dict, Optional, Tuple

#: (company_id, kpi) -> goal value. Empty until SD-24 lands a "set a
#: goal" endpoint that writes into it.
kpi_goals_store: Dict[Tuple[str, str], float] = {}


def goal_for(company_id: str, kpi: str) -> Optional[float]:
    """This company's saved goal for one KPI, or None if none has ever
    been set (the only state possible before SD-24 lands a writer).
    Scoped strictly by company_id — never reachable via another
    company's id.
    """
    return kpi_goals_store.get((company_id, kpi))
