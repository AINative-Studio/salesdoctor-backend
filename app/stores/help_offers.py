"""SD-53: As a founder, I want a help offer next to a real gap, so that I
know where AINative can help.

Endpoint: GET /companies/{id}/help-offers (app/routers/help_offers.py)

Acceptance criteria:
- An offer appears beside a missing connector, a data gap or a coach
  finding.
- It names the specific gap and never shows when the gap is not real.

"Code to reuse" on the SD-53 issue: "None found. Build new. 'Never shows
when gap isn't real' needs 3 real gap-detectors, not a static banner —
may be tight for 3 distinct detectors." Confirmed by reading this repo's
own code (not invented): a help offer has exactly three possible gap
types per docs/prd.md's "Handoff from gaps" row ("Offer help next to a
missing connector, a data gap in the report or a coach finding that
needs automation") —

1. A missing connector: this story reuses app/routers/connections.py's
   own "connected"/"not_connected" signal (each registered connector's
   real `test_connection()`, via the same CONNECTOR_REGISTRY), never a
   second, separate notion of "missing".
2. A data gap in a report: this story reuses app/stores/reports.py's
   own `ReportFigure` — a figure whose `value is None` *is* this repo's
   existing, real representation of "the report fills from saved
   numbers... a missing source shows as missing" (reports.py's own
   docstring). This detector reads a company's already-saved reports;
   it computes nothing new.
3. A coach finding that needs automation: docs/prd.md puts "Coach:
   Rulebook search, call scoring, Knowledge Gap Bank, draft follow-ups"
   at SD-41 to SD-48 — every one of those still open and unbuilt in this
   repo (confirmed: no coach/finding/knowledge-gap store or router
   exists anywhere in app/). There is no real coach-finding data to
   detect a gap from yet, so this detector intentionally returns no
   offers — exactly the AC's own rule ("never shows when gap isn't
   real") applied to the case where there is no producer data at all,
   not just no current gap. Same sequencing precedent as
   app/stores/moves.py (SD-33) shipping its urgency ranking ahead of the
   alert/account-health stories that will eventually feed it: this
   store ships the structural slot for a coach-finding offer
   (`gap_type="coach_finding"` is a valid value below) so that wiring
   real detection is a small addition to *this* module once SD-41/
   SD-48-era content lands, not a new mechanism — but it fabricates
   nothing in the meantime.

Detection reads two already-existing, already-company-scoped stores
(connection test_connection() results and reports_store) and returns a
plain list — no model call computes, ranks, or invents an offer (DoD:
"No AI arithmetic"). Both of the real detectors are read-only: the
connector detector only calls `test_connection()` (never fetch_rows()/
sync()), and the report detector only reads reports_store (DoD:
"Read-only connectors").

Row-level security: every detector is parameterized strictly by
company_id and only ever reads that company's own connector credentials
(via app/routers/connections.py's `_instantiate_connector`) and that
company's own reports_store entries — never another company's (proven
by tests/test_help_offers.py's row-level-security test, same pattern as
test_moves.py and test_reports.py).
"""
from __future__ import annotations

from typing import List, Literal

from pydantic import BaseModel

from app.connectors.registry import CONNECTOR_REGISTRY
from app.stores.reports import reports_store

GapType = Literal["missing_connector", "report_data_gap", "coach_finding"]


class HelpOffer(BaseModel):
    """One help offer next to one real, named gap."""

    gap_type: GapType
    title: str
    detail: str


async def _missing_connector_offers(company_id: str) -> List[HelpOffer]:
    """One offer per connector tool this company has not connected yet.

    Reuses app/routers/connections.py's own connected/not_connected
    signal: a connector's real `test_connection()`, built the same way
    that router builds it (its own saved credential, decrypted, or no
    credential at all) — never a second, parallel notion of "missing".
    Imported here (not re-exported) to avoid a circular import between
    the router and this store; this is a read-only call, same
    restriction connections.py itself already documents.
    """
    from app.routers.connections import _instantiate_connector

    offers: List[HelpOffer] = []
    for tool, connector_cls in CONNECTOR_REGISTRY.items():
        connector = _instantiate_connector(connector_cls, company_id, tool)
        reachable = await connector.test_connection()
        if not reachable:
            offers.append(
                HelpOffer(
                    gap_type="missing_connector",
                    title=f"Connect {tool}",
                    detail=f"{tool} is not connected yet for this company.",
                )
            )
    return offers


def _report_data_gap_offers(company_id: str) -> List[HelpOffer]:
    """One offer per missing figure on this company's own saved reports.

    Reuses app/stores/reports.py's own ReportFigure.value is None as the
    real signal for "a data gap in the report" — never a separate,
    invented notion of "gap". Scoped strictly by company_id via
    reports_store's own per-company bucket.
    """
    offers: List[HelpOffer] = []
    for report in reports_store.get(company_id, []):
        for figure in report.figures:
            if figure.value is None:
                offers.append(
                    HelpOffer(
                        gap_type="report_data_gap",
                        title=f"Fill in {figure.label}",
                        detail=(
                            f"The {report.period} report has no saved "
                            f"number yet for {figure.label} ({figure.kpi})."
                        ),
                    )
                )
    return offers


def _coach_finding_offers(company_id: str) -> List[HelpOffer]:
    """No coach-finding offers yet — intentionally.

    SD-41 to SD-48 (Rulebook search, call scoring, Knowledge Gap Bank)
    are still open/unbuilt in this repo, so there is no real
    coach-finding data to check a gap against. Returning an empty list
    here is the AC's "never shows when the gap isn't real" rule applied
    to "no producer data exists at all" — not a placeholder offer.
    """
    return []


async def detect_help_offers(company_id: str) -> List[HelpOffer]:
    """Every real, currently-true help offer for this company, across all
    three gap types. Scoped strictly by company_id — never reachable via
    another company's id (row-level security)."""
    offers: List[HelpOffer] = []
    offers.extend(await _missing_connector_offers(company_id))
    offers.extend(_report_data_gap_offers(company_id))
    offers.extend(_coach_finding_offers(company_id))
    return offers
