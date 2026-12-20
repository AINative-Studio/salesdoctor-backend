"""In-process headline-KPI selection store, keyed by company_id.

SD-51 scope only: give a company a place to save which of SD-19's fixed
six HEADLINE_KPIS (app/metrics/headline_kpis.HEADLINE_KPIS) it has chosen
to show on its scorecard -- same deliberate in-memory dict pattern as
app/stores/kpis.py (SD-19/SD-24) and app/stores/kpi_history.py (SD-22),
ahead of SD-04's real dedicated-Postgres RLS table.

Scope note (see app/routers/headline_kpi_selection.py's module docstring
for the full reasoning): "the available set" a founder picks from is
HEADLINE_KPIS's existing fixed six, never a broader catalog -- nothing in
this repo computes KPIs outside that list yet, and SD-19/SD-21's own
docstrings already made and documented this same choice ahead of this
story landing.

A company that has never called PUT /companies/{id}/headline-kpis has no
entry in this store at all -- `selected_kpis_for` returns all six
HEADLINE_KPIS keys by default in that case (never zero KPIs by default,
per this story's own AC: "the scorecard shows the chosen ones with their
goals," which only makes sense once something is always chosen).
"""
from typing import Dict, List, Tuple

from app.metrics.headline_kpis import HEADLINE_KPIS

#: company_id -> the ordered tuple of HEADLINE_KPIS keys this company has
#: chosen to show. Empty until a caller sets a selection via PUT
#: /companies/{id}/headline-kpis.
headline_kpi_selection_store: Dict[str, Tuple[str, ...]] = {}


def selected_kpis_for(company_id: str) -> List[str]:
    """This company's chosen headline KPI keys, in HEADLINE_KPIS's own
    fixed display order -- or every HEADLINE_KPIS key (also in that
    order) if this company has never set a selection. Scoped strictly by
    company_id -- never reachable via another company's id.
    """
    selection = headline_kpi_selection_store.get(company_id)
    if selection is None:
        return list(HEADLINE_KPIS)
    return [kpi for kpi in HEADLINE_KPIS if kpi in selection]


def set_selected_kpis(company_id: str, kpis: List[str]) -> None:
    """Set or change this company's chosen headline KPIs. Always
    replaces any previous selection for this company -- a selection has
    exactly one current value, never a history of past selections (same
    replace-not-append convention as app/stores/kpis.py's `set_goal`).
    Validation of count (5-6) and membership in HEADLINE_KPIS is the
    router's job, not this store's -- this function trusts its caller.
    """
    headline_kpi_selection_store[company_id] = tuple(kpis)
