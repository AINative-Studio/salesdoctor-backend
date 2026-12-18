"""SD-64: As a company, I want ClickUp connected, so that onboarding tasks
and launch dates flow in.

Per the gap analysis (docs/gap-analysis.md, SD-64 row): "Build new. None
found." No sibling repo has a ClickUp client to reuse. The gap analysis
flagged one open question -- "ClickUp OAuth app registration is an
external prerequisite, not yet confirmed" -- but that does not gate a
read-only connector: ClickUp's own REST API accepts a personal API token
directly as the `Authorization` header value (no "Bearer " prefix, same
shape as SD-91's Linear connector), so no OAuth app registration or
redirect flow is required to read tasks. This follows the same shared
contract (app/connectors/base.py, SD-11) and the same per-company pasted
credential from the vault (SD-08) that SD-65's ZendeskConnector and
SD-91's LinearConnector already use -- a company pastes their own
ClickUp personal API token through PUT /companies/{id}/connections/
clickup, the same as every other connector in this contract.

Read-only by design (AC + DoD "Read-only connectors"): the only call this
connector makes is a GET against ClickUp's `GET /api/v2/team/{team_id}/
task` endpoint. Nothing here creates, updates or deletes a ClickUp task.

Tasks map directly to ClickUp's own "tasks," and launch dates map to
ClickUp's own `due_date` field on a task (AC: "It reads tasks and launch
dates") -- the same epoch-millisecond string ClickUp's API returns is
passed through unmodified (DoD: "No AI arithmetic" -- no parsing,
conversion, or calculation is performed on it here).

Same PII-minimization discipline as SD-65's Zendesk and SD-91's Linear
connectors: a ClickUp task payload carries an `assignees` list (id,
email, username) and a free-text `description` that can hold
customer-identifying content. Neither field is read into a stored/yielded
row -- only a fixed allow-list of account-level task fields (id, name,
status, due date) is kept.

Idempotent reruns follow the same mechanism as every other connector in
this contract: each row is upserted into app/stores/crm_records.py keyed
by ClickUp's own task id, so a rerun with the same upstream id overwrites
that row in place instead of appending a second copy.

DoD: "No AI arithmetic." This module does no scoring, classification, or
numeric transformation of task data -- it only reads and yields a
minimized ClickUp task shape, same as the other connectors in this
contract.

`team_id`: ClickUp scopes the tasks-list endpoint by workspace ("team")
id in the URL path. No per-company ClickUp team-id store exists yet
(same situation SD-65 hit with Zendesk's subdomain, and SD-87 hit with
ServiceOS's org id) -- accepting it as a constructor param keeps this
connector ready for that once a dedicated store lands, without requiring
a signature change.
"""
from __future__ import annotations

from typing import AsyncGenerator, Optional

import httpx

from app.connectors.base import BaseConnector
from app.connectors.registry import register_connector
from app.stores.crm_records import upsert_record

_BASE_URL = "https://api.clickup.com/api/v2"
_TIMEOUT_SECONDS = 10.0
_DEFAULT_TEAM_ID = "0"


@register_connector
class ClickUpConnector(BaseConnector):
    """Read-only ClickUp connector: onboarding tasks and their launch
    dates (ClickUp's own `due_date` field), no assignee identity or
    free-text description stored.
    """

    tool = "clickup"

    def __init__(
        self,
        api_key: Optional[str] = None,
        company_id: Optional[str] = None,
        team_id: Optional[str] = None,
    ) -> None:
        super().__init__()
        self._api_key = api_key
        self._company_id = company_id
        self._team_id = team_id or _DEFAULT_TEAM_ID

    def _headers(self) -> dict:
        # ClickUp's personal API token auth is the raw token as the
        # Authorization header value -- no "Bearer " prefix, same shape
        # as SD-91's Linear connector.
        return {"Authorization": f"{self._api_key}", "Accept": "application/json"}

    def _tasks_url(self) -> str:
        return f"{_BASE_URL}/team/{self._team_id}/task"

    async def test_connection(self) -> bool:
        """A key that can read one page of tasks counts as reachable. No
        key configured, or a transport/HTTP error, are both treated as
        unreachable, never a crash.
        """
        if not self._api_key:
            return False
        try:
            async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
                resp = await client.get(self._tasks_url(), headers=self._headers())
            return resp.status_code == 200
        except httpx.HTTPError:
            return False

    def _minimize(self, task: dict) -> dict:
        """Strip a raw ClickUp task down to the account-level,
        non-identifying task fields this connector is allowed to store
        -- `assignees` and `description` are dropped, never read into
        the returned row.
        """
        status = task.get("status") or {}
        return {
            "record_type": "task",
            "external_id": str(task["id"]),
            "title": task.get("name"),
            "status": status.get("status"),
            "launch_date": task.get("due_date"),
        }

    def _store(self, external_id: str, data: dict) -> None:
        if self._company_id is not None:
            upsert_record(self._company_id, self.tool, "task", external_id, data)

    async def fetch_rows(self) -> AsyncGenerator[dict, None]:
        if not self._api_key:
            raise ValueError("No ClickUp API key configured for this company")

        async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
            page = 0
            while True:
                resp = await client.get(
                    self._tasks_url(),
                    headers=self._headers(),
                    params={"page": page},
                )
                resp.raise_for_status()
                body = resp.json()
                tasks = body.get("tasks", [])

                for task in tasks:
                    row = self._minimize(task)
                    self._store(row["external_id"], row)
                    yield row

                if body.get("last_page", True) or not tasks:
                    break
                page += 1
