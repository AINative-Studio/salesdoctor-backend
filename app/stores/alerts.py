"""In-process alert store and push-not-poll notification bus, keyed by
company_id.

SD-39 scope: give each company's listeners a way to receive a new alert
the instant it's published, without polling — same deliberate in-memory
scope as app/stores/companies.py (SD-02), app/stores/moves.py (SD-33) and
app/stores/kpi_history.py (SD-22), ahead of SD-04's real dedicated-
Postgres RLS table.

"Code to reuse" on the SD-39 issue names core's
`core/src/backend/app/services/agent_event_bus.py` (`AgentEventBus`) — a
real, working push-based pattern: publish a NOTIFY on a per-subject
Postgres channel, and a dedicated LISTEN connection per listener
delivers it instantly instead of being polled for. Read directly before
writing this module. That implementation is Postgres-specific
(`asyncpg.connect` against a direct, non-pooled DSN, `pg_notify`) and
this repo has no Postgres/asyncpg anywhere yet (confirmed: no
`DATABASE_URL`/asyncpg usage outside core). So this module adapts the
*shape* of that pattern — one channel per subject (here, company_id), a
push the instant something is published, a keepalive so an idle
connection doesn't look dead — onto this repo's in-process model: an
`asyncio.Queue` per (subscriber, company), fed directly by
`publish_alert`. Swapping this for a real pub/sub (Postgres NOTIFY or
otherwise) is SD-04's job, not SD-39's — same precedent as every other
store module in this repo.

Alerts themselves are append-only (same rule as kpi_history_store and
sync_runs_store): publishing never overwrites a prior alert, only adds a
new one.

SD-37 adds a `status` field (open/acknowledged/resolved) on top of that
same record, plus `set_alert_status` to change it — the one field on the
Alert that is mutable, same convention as moves_store's `done` flag
(SD-34). Only the manual half of SD-37's AC lives here: a person
acknowledging or resolving an alert. The other half of that AC — an alert
auto-closing when its KPI returns to green — needs SD-36's rule content
(which KPI/threshold each alert watches, what "green" means for it)
before it can call this same `set_alert_status`; that wiring is SD-36's
follow-up, not a new mechanism.
"""
import asyncio
import uuid
from datetime import datetime, timezone
from typing import Dict, List, Literal

from pydantic import BaseModel, Field

KEEPALIVE_SECONDS = 30

AlertStatus = Literal["open", "acknowledged", "resolved"]


class Alert(BaseModel):
    """One alert raised for one company."""

    id: str
    company_id: str
    message: str
    severity: str = "info"
    status: AlertStatus = "open"
    # SD-60: which alert_rules.AlertRule raised this alert, if any -- lets
    # a vote on this alert also tally against that rule (see
    # app/routers/alerts.py's vote_on_alert and app/stores/alert_rules.py).
    # None for alerts raised outside any tracked rule (e.g. ad hoc/manual
    # alerts, or every alert published before this field existed).
    rule_id: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


# company_id -> [Alert], append-only, oldest first.
alerts_store: Dict[str, List[Alert]] = {}

# company_id -> set of asyncio.Queue, one per active listener on that
# company's stream. A listener only ever appears under the one company_id
# it subscribed to, which is what keeps delivery row-level-secure: a
# publish for company A can only reach queues filed under company A.
_subscribers: Dict[str, "set[asyncio.Queue]"] = {}


def alerts_for_company(company_id: str) -> List[Alert]:
    """Every alert ever published for this company, oldest first. Scoped
    strictly by company_id — never reachable via another company's id.
    """
    return list(alerts_store.get(company_id, []))


def get_alert(company_id: str, alert_id: str) -> Alert | None:
    """One company's alert by id, or None if it doesn't exist for that
    company. Scoped strictly by company_id — an alert_id that belongs to
    a different company is never returned (row-level security; SD-37)."""
    for alert in alerts_store.get(company_id, []):
        if alert.id == alert_id:
            return alert
    return None


def set_alert_status(company_id: str, alert_id: str, status: AlertStatus) -> Alert | None:
    """Change one alert's status (SD-37 AC: "A person can also
    acknowledge or resolve it"). `status` is a single field on the shared
    alert record, not per-viewer state, so this write is immediately
    visible to every subsequent read of this alert, by anyone — same
    convention as moves_store.set_move_done. Returns the updated alert, or
    None if no such alert exists for this company."""
    alert = get_alert(company_id, alert_id)
    if alert is None:
        return None
    alert.status = status
    return alert


def subscribe(company_id: str) -> "asyncio.Queue":
    """Register a new listener for this company and return the queue it
    will receive pushed alerts on. Call `unsubscribe` when the listener
    disconnects so the queue doesn't leak.
    """
    queue: asyncio.Queue = asyncio.Queue()
    _subscribers.setdefault(company_id, set()).add(queue)
    return queue


def unsubscribe(company_id: str, queue: "asyncio.Queue") -> None:
    """Remove a listener's queue. Safe to call even if it's already gone."""
    subscribers = _subscribers.get(company_id)
    if subscribers is not None:
        subscribers.discard(queue)
        if not subscribers:
            _subscribers.pop(company_id, None)


def publish_alert(
    company_id: str, message: str, severity: str = "info", rule_id: str | None = None
) -> Alert:
    """Record a new alert for this company and push it to every listener
    currently subscribed to this company's stream — the push-not-poll
    step that satisfies the AC ("a new alert appears ... without
    refreshing"). Never overwrites a prior alert; only appends.

    `rule_id` (SD-60) records which alert_rules.AlertRule raised this
    alert, if any, so a later vote on it can also tally against that
    rule. Optional and defaults to None so every existing caller keeps
    working unchanged.

    Scoped strictly by company_id: this can only ever enqueue onto queues
    filed under this exact company_id (row-level security) — a listener
    on a different company's stream never sees this alert.
    """
    alert = Alert(
        id=str(uuid.uuid4()),
        company_id=company_id,
        message=message,
        severity=severity,
        rule_id=rule_id,
    )
    alerts_store.setdefault(company_id, []).append(alert)

    event = {
        "type": "alert",
        "timestamp": alert.created_at.isoformat(),
        "data": alert.model_dump(mode="json"),
    }
    for queue in _subscribers.get(company_id, set()):
        queue.put_nowait(event)

    return alert
