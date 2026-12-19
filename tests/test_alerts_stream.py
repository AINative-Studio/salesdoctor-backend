"""SD-39: As a user, I want new alerts pushed to my open page, so that I
see them without refreshing.

Endpoint: GET /companies/{id}/alerts/stream

Acceptance criteria:
- A new alert appears on an open page within a minute.

"Code to reuse" on the SD-39 issue: core's
`core/src/backend/app/api/v1/endpoints/agent_events_sse.py` plus its
`AgentEventBus` service (`core/src/backend/app/services/agent_event_bus.py`)
— confirmed real, a working SSE endpoint that pushes events via Postgres
LISTEN/NOTIFY instead of polling. Read directly before writing anything
here: that pattern assumes a dedicated Postgres connection per listener
(`asyncpg.connect` against a direct, non-pooled DSN) and a `pg_notify`
call to publish.

This repo has no Postgres/asyncpg anywhere — every store so far
(companies, members, moves, kpi_history, sync_runs, ...) is a deliberate
in-process dict, same scope as SD-02/SD-04's sequencing note (real
dedicated-Postgres RLS tables land later, under SD-04). So this story
adapts the *shape* of the core pattern (push-not-poll via an async
generator the SSE handler awaits, one channel per company, a keepalive so
an idle connection doesn't look dead) onto this repo's in-process model:
an `asyncio.Queue` per company fed by `publish_alert`, not a Postgres
channel. Swapping this for a real pub/sub (Postgres NOTIFY or otherwise)
is SD-04's job, not SD-39's — same precedent as every other store module
in this repo.

DoD:
- Starts with a failing test (this file's red commit).
- Read-only connectors: N/A — this endpoint streams this service's own
  alert store; nothing here calls out to or writes back to a connector.
- No AI arithmetic: nothing here is computed by a model.
- Row-level security test passes: a listener on company A's stream must
  never receive an alert published for company B (same pattern as
  test_moves.py's and test_kpi_trend.py's row-level-security tests).
"""
import asyncio
import json

from fastapi.testclient import TestClient

import app.routers.alerts as alerts_router_module
from app.auth.ainative_auth import require_ainative_user
from app.main import app
from app.stores.alerts import alerts_store, publish_alert, subscribe
from app.stores.companies import companies_store

client = TestClient(app)

OWNER = {
    "status": "READY",
    "email": "owner@example.com",
    "user_id": "11111111-1111-1111-1111-111111111111",
    "project_id": "proj-1",
    "organization_id": "org-1",
    "auth_method": "api_key",
    "tier": "pro",
    "role": "user",
}


def _override_verified_user():
    return OWNER


def setup_function():
    companies_store.clear()
    alerts_store.clear()
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    alerts_store.clear()


def _create_company(name="Acme Inc"):
    resp = client.post("/companies", json={"name": name})
    assert resp.status_code == 201
    return resp.json()


def test_publishing_an_alert_pushes_it_to_a_subscriber_without_polling():
    """Core AC: a new alert reaches an open listener without the listener
    polling for it — this proves the push mechanism itself, independent
    of the HTTP/SSE wiring."""

    async def scenario():
        company = _create_company()
        queue = subscribe(company["id"])
        try:
            alert = publish_alert(company["id"], "Deal gone dark", severity="warning")
            received = await asyncio.wait_for(queue.get(), timeout=1.0)
        finally:
            pass
        return alert, received

    alert, received = asyncio.run(scenario())
    assert received["type"] == "alert"
    assert received["data"]["id"] == alert.id
    assert received["data"]["message"] == "Deal gone dark"


def test_alerts_stream_requires_authentication():
    company = _create_company()
    app.dependency_overrides.pop(require_ainative_user, None)

    resp = client.get(f"/companies/{company['id']}/alerts/stream")

    assert resp.status_code == 401


def test_alerts_stream_404s_for_unknown_company():
    resp = client.get("/companies/does-not-exist/alerts/stream")

    assert resp.status_code == 404


def test_alerts_stream_sends_a_connected_event_then_the_new_alert():
    company = _create_company()

    with client.stream("GET", f"/companies/{company['id']}/alerts/stream") as resp:
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/event-stream")

        lines = resp.iter_lines()

        def _next_data_line():
            for line in lines:
                if line.startswith("data: "):
                    return line
            raise AssertionError("stream ended before a data line arrived")

        first = _next_data_line()
        connected = json.loads(first[len("data: "):])
        assert connected["type"] == "connected"

        publish_alert(company["id"], "Deal gone dark", severity="warning")

        second = _next_data_line()
        event = json.loads(second[len("data: "):])
        assert event["type"] == "alert"
        assert event["data"]["message"] == "Deal gone dark"


def test_alerts_stream_sends_a_keepalive_frame_when_idle(monkeypatch):
    """When no alert is published before KEEPALIVE_SECONDS elapses, the
    stream must still push a `keepalive` frame rather than letting an
    idle connection go silent (AC's "within a minute" guarantee depends
    on the connection itself never looking dead). Patches the router's
    own KEEPALIVE_SECONDS down to a few milliseconds so the test doesn't
    have to wait 30 real seconds for the timeout branch."""
    monkeypatch.setattr(alerts_router_module, "KEEPALIVE_SECONDS", 0.01)
    company = _create_company()

    with client.stream("GET", f"/companies/{company['id']}/alerts/stream") as resp:
        assert resp.status_code == 200
        lines = resp.iter_lines()

        def _next_data_line():
            for line in lines:
                if line.startswith("data: "):
                    return line
            raise AssertionError("stream ended before a data line arrived")

        first = _next_data_line()
        connected = json.loads(first[len("data: "):])
        assert connected["type"] == "connected"

        second = _next_data_line()
        event = json.loads(second[len("data: "):])
        assert event["type"] == "keepalive"


def test_alerts_published_for_one_company_never_reach_another_companys_stream_row_level_security():
    """Row-level security: company A's alerts must never be delivered to
    a listener on company B's stream, even though both are served by the
    same process-wide store (same pattern as test_moves.py's and
    test_kpi_trend.py's row-level-security tests)."""
    company_a = _create_company("Acme Inc")
    company_b = _create_company("Beta Co")

    queue_b = subscribe(company_b["id"])
    publish_alert(company_a["id"], "Acme-only alert", severity="warning")

    assert queue_b.empty()
