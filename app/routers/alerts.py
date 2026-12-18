"""SD-39: As a user, I want new alerts pushed to my open page, so that I
see them without refreshing.

Endpoint: GET /companies/{id}/alerts/stream

Acceptance criteria:
- A new alert appears on an open page within a minute.

"Code to reuse" on the SD-39 issue names core's
`core/src/backend/app/api/v1/endpoints/agent_events_sse.py` — a real,
working SSE endpoint that returns a `StreamingResponse` of
`data: {...}\n\n` frames over an async generator fed by Postgres
LISTEN/NOTIFY. Read directly before writing this. This repo has no
Postgres/asyncpg anywhere (see app/stores/alerts.py's module docstring
for why), so this endpoint is wired to that module's in-process
publish/subscribe queue instead of a Postgres channel — same
`text/event-stream` framing and `connected`/keepalive envelope shape as
the core pattern, adapted onto this repo's store model.

DoD:
- Starts with a failing test: tests/test_alerts_stream.py's red commit.
- Read-only connectors: N/A — this endpoint streams this service's own
  alert store; nothing here calls out to or writes back to a connector.
- No AI arithmetic: nothing here is computed by a model.
- Row-level security test passes: a listener on company A's stream can
  only ever receive alerts published for company A — enforced by
  app/stores/alerts.py's per-company subscriber queues, proven by a
  dedicated test (same pattern as test_moves.py's and
  test_kpi_trend.py's row-level-security tests).

SD-37: As a user, I want alerts to resolve on their own, so that the list
stays honest.

Endpoint: PATCH /companies/{id}/alerts/{alert_id}

Acceptance criteria:
- An alert closes when its KPI returns to green.
- A person can also acknowledge or resolve it.

Scope note (see this story's PR body): the auto-resolve-on-green half of
the AC depends on SD-36's rule content (which KPI/threshold each alert
watches, and what "green" means for it) — still blocked per SD-36's own
issue comment, re-confirmed against current main before starting this
story. This router ships the half that is not content-blocked: the
manual PATCH a person uses to acknowledge or resolve an alert, via
app/stores/alerts.py's `set_alert_status`. Once SD-36 lands real
rule/threshold content, wiring "KPI back to green" to call that same
function is SD-36's follow-up, not a new mechanism here.

"Code to reuse" on the SD-37 issue: "None found. Build new." — confirmed;
this follows the same shape as app/routers/moves.py's SD-34 PATCH (toggle
a field on a shared record, company-scoped, 404 on an unknown id).

DoD:
- Starts with a failing test: tests/test_alerts.py's red commit.
- Read-only connectors: N/A — this only ever touches this service's own
  alert store, never an external connector.
- No AI arithmetic: status is a plain, explicit string set by the caller;
  nothing here is computed or inferred by a model.
- Row-level security test passes: an alert can only be read or patched
  through the company_id it actually belongs to (see
  test_resolving_an_alert_is_scoped_to_its_own_company_row_level_security).

SD-38: As a user, I want to vote Useful or Noise on an alert, so that the
rules improve.

Endpoint: PUT /companies/{id}/alerts/{alert_id}/vote

Acceptance criteria:
- A vote saves in one click and can be changed.
- Votes are stored through the platform feedback service.

"Code to reuse" on the SD-38 issue: "Reuse as is (platform) / Build new
(wiring)" -- core's real, working RLHF feedback service
(core/src/backend/app/api/v1/endpoints/rlhf.py:97, confirmed by reading
it directly). See app/connectors/rlhf_feedback.py's module docstring for
why this wiring calls *two* of core's RLHF endpoints (log an interaction,
then submit feedback against it) rather than one: core's
rlhf_feedback.interaction_id is a real foreign key into
rlhf_interactions, so feedback can't be posted for an id that was never
logged first.

DoD:
- Starts with a failing test: tests/test_alert_vote.py's red commit.
- Read-only connectors: N/A -- voting is an explicit write-through to the
  platform feedback service by design (the AC itself requires it); this
  is not a connector that only ever reads.
- No AI arithmetic: the vote is the literal value the caller chose;
  nothing here is computed or inferred by a model.
- Row-level security test passes: a vote can only be cast on an alert
  through the company_id it actually belongs to (see
  test_voting_is_scoped_to_its_own_company_row_level_security).
"""
import asyncio
import json

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from fastapi.responses import StreamingResponse

from app.auth.ainative_auth import require_ainative_user
from app.connectors.rlhf_feedback import RlhfFeedbackError, log_interaction, submit_feedback
from app.stores.alert_rules import record_rule_vote
from app.stores.alert_votes import Vote, get_vote_record, record_vote
from app.stores.alerts import (
    KEEPALIVE_SECONDS,
    Alert,
    AlertStatus,
    get_alert,
    set_alert_status,
    subscribe,
    unsubscribe,
)
from app.stores.companies import companies_store

router = APIRouter()


class UpdateAlertRequest(BaseModel):
    status: AlertStatus


class VoteAlertRequest(BaseModel):
    vote: Vote


class VoteAlertResponse(BaseModel):
    vote: Vote


_VOTE_TO_FEEDBACK_TYPE = {"useful": "thumbs_up", "noise": "thumbs_down"}


def _require_company(company_id: str) -> None:
    if company_id not in companies_store:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")


@router.get("/companies/{company_id}/alerts/stream")
async def stream_alerts(
    company_id: str,
    user: dict = Depends(require_ainative_user),
) -> StreamingResponse:
    """Server-Sent Events stream of this company's alerts.

    Pushes each new alert the instant it's published (AC: "within a
    minute" — in practice, immediately) rather than the client polling
    for it. Sends a `connected` frame on open and a `keepalive` frame
    every KEEPALIVE_SECONDS so an idle connection doesn't look dead —
    same envelope shape as core's agent_events_sse.py.

    Scoped strictly by company_id: `subscribe` files this listener's
    queue only under this exact company_id, so it can never receive an
    alert published for a different company (row-level security).
    """
    _require_company(company_id)

    async def event_generator():
        queue = subscribe(company_id)
        try:
            yield f"data: {json.dumps({'type': 'connected', 'company_id': company_id})}\n\n"
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=KEEPALIVE_SECONDS)
                    yield f"data: {json.dumps(event)}\n\n"
                except asyncio.TimeoutError:
                    yield f"data: {json.dumps({'type': 'keepalive'})}\n\n"
        finally:
            unsubscribe(company_id, queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.patch("/companies/{company_id}/alerts/{alert_id}", response_model=Alert)
async def update_alert(
    company_id: str,
    alert_id: str,
    body: UpdateAlertRequest,
    user: dict = Depends(require_ainative_user),
) -> Alert:
    """SD-37 AC: "A person can also acknowledge or resolve it." Sets
    `status` on the shared alert record, scoped strictly to this
    company_id (row-level security) — an alert belonging to another
    company 404s here, same as an unknown alert_id.

    The other half of SD-37's AC — an alert auto-closing when its KPI
    returns to green — is not wired here; it depends on SD-36's rule
    content (still blocked, re-confirmed on this story's issue). This
    endpoint is the mechanism a future auto-resolve path will also call.
    """
    _require_company(company_id)

    if get_alert(company_id, alert_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Alert not found")

    alert = set_alert_status(company_id, alert_id, body.status)
    return alert


@router.put("/companies/{company_id}/alerts/{alert_id}/vote", response_model=VoteAlertResponse)
async def vote_on_alert(
    company_id: str,
    alert_id: str,
    body: VoteAlertRequest,
    user: dict = Depends(require_ainative_user),
) -> VoteAlertResponse:
    """SD-38 AC: "A vote saves in one click and can be changed" and
    "Votes are stored through the platform feedback service." Scoped
    strictly to this company_id (row-level security) — an alert
    belonging to another company 404s here, same as an unknown
    alert_id.

    The vote is written through to core's real RLHF feedback service
    (app/connectors/rlhf_feedback.py) rather than only recorded locally
    — that write-through is what satisfies the second AC. The first
    vote on an alert logs a new interaction for it; a later, changed
    vote reuses that same interaction_id (app/stores/alert_votes.py)
    and only submits a new feedback entry, so re-voting never creates a
    duplicate interaction in core.

    SD-60: when this alert carries a rule_id, the vote also tallies
    against that rule (app/stores/alert_rules.py), which may quiet it
    once Toby's vote-count/ratio thresholds are crossed. An alert with
    no rule_id (rule_id is None) never touches any rule — there is
    nothing to attribute the vote to.
    """
    _require_company(company_id)

    alert = get_alert(company_id, alert_id)
    if alert is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Alert not found")

    existing = get_vote_record(company_id, alert_id)
    # RLHF is mounted per-project (/projects/{project_id}/rlhf/...) on
    # core; the caller's own project_id comes back on the verified
    # identity from require_ainative_user (core's verify endpoint),
    # exactly like every other field already read off `user` elsewhere
    # in this codebase — there is no separate, service-level project id
    # to use instead.
    project_id = user["project_id"]

    try:
        if existing is not None:
            interaction_id = existing["interaction_id"]
        else:
            interaction = await log_interaction(
                project_id=project_id,
                prompt="Alert raised for review: vote Useful or Noise.",
                response=alert.message,
                agent_id="alert-engine",
                session_id=company_id,
            )
            interaction_id = interaction["interaction_id"]

        await submit_feedback(
            project_id=project_id,
            interaction_id=interaction_id,
            feedback_type=_VOTE_TO_FEEDBACK_TYPE[body.vote],
        )
    except RlhfFeedbackError as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            f"Platform feedback service unavailable: {exc}",
        )

    record = record_vote(company_id, alert_id, body.vote, interaction_id)

    if alert.rule_id is not None:
        record_rule_vote(company_id, alert.rule_id, body.vote)

    return VoteAlertResponse(vote=record["vote"])
