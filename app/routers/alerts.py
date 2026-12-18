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
"""
import asyncio
import json

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse

from app.auth.ainative_auth import require_ainative_user
from app.stores.alerts import KEEPALIVE_SECONDS, subscribe, unsubscribe
from app.stores.companies import companies_store

router = APIRouter()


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
