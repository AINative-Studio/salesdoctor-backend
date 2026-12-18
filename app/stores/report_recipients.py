"""In-process report-recipient-list store, keyed by company_id.

SD-76 scope only: each company's saved investor-update recipient list
(email addresses the approved report sends to) -- same deliberate
in-memory scope as app/stores/report_template.py (SD-71) and
app/stores/companies.py (SD-02), ahead of SD-04's real dedicated-Postgres
RLS table. Swapping this dict for the real table is SD-04's job, not
SD-76's.

"Code to reuse" on the SD-76 issue names core's ledger reporting.py
`share_report` as possibly covering "send to list." Read directly
(core/src/backend/app/api/v1/ledger/reporting.py, `share_report` +
`ReportShareResponse`): it generates a single shareable *link* for a
report -- there is no recipient-list concept there at all, confirmed by
reading its request/response models. docs/gap-analysis.md's own SD-76
row flags exactly this risk ("might be single-link sharing, not a
managed add/remove recipient list") and it is correct: nothing is
reused from that endpoint beyond the GET-returns-defaults /
PUT-replaces-config shape this repo already uses elsewhere
(app/stores/report_template.py, SD-71; app/stores/cleaning_rules.py,
SD-14) -- the list itself, and sending to it, is new.
"""
from __future__ import annotations

from typing import Dict, List

from pydantic import BaseModel, Field


class ReportRecipientList(BaseModel):
    #: Plain `str`, validated by the router's request model
    #: (`_EMAIL_RE`, same convention as app/routers/investors.py's
    #: `InviteInvestorRequest`) rather than pydantic's `EmailStr`, which
    #: needs the `email-validator` package this repo doesn't depend on.
    emails: List[str] = Field(
        default_factory=list,
        description="The saved investor-update recipient list for this company.",
    )


#: Keyed by company_id. A company with no saved list yet has an empty
#: list (get_report_recipients returns ReportRecipientList(emails=[]))
#: rather than inventing recipients -- same "missing is missing, never
#: fabricated" rule as app/stores/reports.py's figures.
report_recipients_store: Dict[str, ReportRecipientList] = {}


def get_report_recipients(company_id: str) -> ReportRecipientList:
    """This company's saved recipient list, or an empty list if it hasn't
    saved one yet. Never falls back to another company's list."""
    return report_recipients_store.get(company_id, ReportRecipientList(emails=[]))


def set_report_recipients(
    company_id: str, recipients: ReportRecipientList
) -> ReportRecipientList:
    """Replace this company's recipient list (AC: "The recipient list can
    be changed."). Scoped strictly by company_id -- never overwrites, nor
    is reachable through, another company's list."""
    report_recipients_store[company_id] = recipients
    return recipients
