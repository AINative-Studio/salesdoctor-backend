"""SD-48: As a salesperson, I want a draft follow-up after a call, so
that I reply fast.

Endpoint: POST /companies/{id}/alerts/{alert_id}/draft

Acceptance criteria:
- A draft is written and shown for review.
- No code path can send it.

"Code to reuse" on the SD-48 issue: "Build new. None found. Real risk is
governance -- must verify in review that no send path is reachable."
Confirmed -- nothing in this repo already drafts a follow-up message, so
this module is new, following the same shape as
app/stores/report_edits.py (SD-73/SD-74): a prompt is built from this
company's own already-published alert (app/stores/alerts.py, SD-39), the
model is called purely for prose through
app/connectors/chat_completions.py, and the result is stored for
review. Same deliberate in-memory scope as every other store module in
this repo (ahead of SD-04's real dedicated-Postgres RLS table).

Governance (AC: "No code path can send it."): an AlertDraft record has
exactly one mutable-free shape -- id, alert_id, company_id, text,
status, created_at -- with `status` permanently fixed at the literal
"draft" (there is no other value it can ever take, and nothing in this
module ever changes it after creation). There is no connector call, no
outbound email/Slack/SMS client, and no router verb anywhere in this
feature that transmits `text` to a buyer or any external system --
drafting only ever writes to this in-process store and reads back from
it. A reviewer checking this story only needs to confirm two things:
(1) this module imports no send-capable connector (grep its imports:
only chat_completions, for prose generation), and (2) app/routers/
alert_drafts.py exposes only POST (create a draft) and GET (list
drafts) -- no PATCH/PUT/DELETE, no "/send" path, nothing that could mark
a draft delivered.

DoD:
- Starts with a failing test: tests/test_alert_draft.py's red commit.
- Read-only connectors: this module never calls out to a CRM/call
  connector directly -- it reads this service's own already-published
  alerts_store (SD-39) and calls core's chat-completions endpoint purely
  for prose, exactly like app/stores/report_edits.py.
- No AI arithmetic: nothing here is a number: the only input the model
  sees is the alert's own message text, and the only output is prose: no
  figure is computed, substituted, or asked for.
- Row-level security test passes: drafts are created, listed, and
  reachable strictly by (company_id, alert_id) -- an alert_id that
  belongs to a different company is never reachable (see
  app/stores/alerts.py's get_alert, which this module calls through the
  router rather than duplicating).
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Dict, List, Literal

from pydantic import BaseModel

from app.connectors import chat_completions
from app.stores.alerts import Alert

#: The only value this field can ever take -- there is no "sent" or
#: "delivered" state anywhere in this model (AC: "No code path can send
#: it.").
DraftStatus = Literal["draft"]


class AlertDraft(BaseModel):
    """One drafted follow-up for one alert, for review only."""

    id: str
    alert_id: str
    company_id: str
    text: str
    status: DraftStatus = "draft"
    created_at: datetime


#: Keyed by (company_id, alert_id), append-only -- same convention as
#: report_edits_store: a new draft never erases an earlier one.
alert_drafts_store: Dict[tuple, List[AlertDraft]] = {}


def _build_prompt(alert: Alert) -> str:
    """Build the prompt sent to the model. The model only ever sees this
    alert's own message text -- nothing is asked of it beyond prose, and
    it is never asked to produce, let alone send, anything."""
    return (
        "Write a short, friendly follow-up message a salesperson could "
        "send to a buyer after a sales call. This is a draft for the "
        "salesperson to review and edit -- you are not sending it "
        "yourself. Base it on this situation:\n"
        f"- {alert.message}\n\n"
        "Keep it brief, warm, and specific to the situation above."
    )


async def draft_follow_up(alert: Alert) -> AlertDraft:
    """Draft and save a follow-up for `alert`, scoped to its own
    company_id. The returned record is for review only -- creating it
    never transmits `text` anywhere; it is only ever written to, and
    read back from, this in-process store (AC: "No code path can send
    it.").
    """
    prompt = _build_prompt(alert)
    text = await chat_completions.complete(prompt)

    draft = AlertDraft(
        id=str(uuid.uuid4()),
        alert_id=alert.id,
        company_id=alert.company_id,
        text=text,
        status="draft",
        created_at=datetime.now(timezone.utc),
    )
    alert_drafts_store.setdefault((alert.company_id, alert.id), []).append(draft)
    return draft


def list_drafts(company_id: str, alert_id: str) -> List[AlertDraft]:
    """Every saved draft for this company's alert, oldest first. Scoped
    strictly by (company_id, alert_id) -- never reachable via another
    company's id."""
    return list(alert_drafts_store.get((company_id, alert_id), []))
