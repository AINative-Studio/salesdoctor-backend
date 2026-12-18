"""SD-91: As a company, I want Linear connected, so that onboarding tasks
and launch dates flow in.

Per the gap analysis (docs/gap-analysis.md, SD-91 row): "Build new. None
found." No sibling repo has a Linear client to reuse. The gap analysis
flagged one open question -- "Linear uses GraphQL, not REST -- the shared
contract needs to generalize or this adds contract work" -- but that is
settled by the contract itself (app/connectors/base.py, SD-11):
`fetch_rows()` is declared as a transport-agnostic async generator with no
assumption about HTTP verb or payload shape. SD-65's ZendeskConnector
(Basic auth) and SD-15's StripeConnector (Bearer + cursor pagination)
already prove the contract flexes to different auth/transport shapes
without any change to base.py or the registry; a single POST carrying a
read-only GraphQL query document fits exactly the same way. No change to
app/connectors/base.py or app/connectors/registry.py was needed here.

Read-only by design (AC + DoD "Read-only connectors"): the only call this
connector makes is a POST to Linear's GraphQL endpoint carrying a `query`
operation (never a `mutation`) that reads the `issues` list. Nothing here
creates, updates or deletes a Linear issue.

Tasks map to Linear's own "issues," and launch dates map to Linear's own
`dueDate` field on an issue -- Linear has no separate "launch date"
concept, and `dueDate` is the field onboarding/launch tooling teams use
for that purpose in Linear today (AC: "It reads tasks and launch dates").

Same PII-minimization discipline as SD-65's Zendesk connector: a Linear
issue payload carries an `assignee` identity (id/name/email) and a
free-text `description` that can hold customer-identifying content.
Neither field is read into a stored/yielded row -- only a fixed
allow-list of account-level task fields (id, title, status, due date) is
kept.

Idempotent reruns follow the same mechanism as every other connector in
this contract: each row is upserted into app/stores/crm_records.py keyed
by Linear's own issue id, so a rerun with the same upstream id overwrites
that row in place instead of appending a second copy.

DoD: "No AI arithmetic." This module does no scoring, classification, or
numeric transformation of task data -- it only reads and yields a
minimized Linear issue shape, same as the other connectors in this
contract.
"""
from __future__ import annotations

from typing import AsyncGenerator, Optional

import httpx

from app.connectors.base import BaseConnector
from app.connectors.registry import register_connector
from app.stores.crm_records import upsert_record

_GRAPHQL_URL = "https://api.linear.app/graphql"
_TIMEOUT_SECONDS = 10.0

#: A single, read-only query: list issues with their id, title, state and
#: due date, plus the fields the minimizer must strip (assignee,
#: description) so they are never carried any further than parsing. No
#: `mutation` operation is ever sent by this connector.
_ISSUES_QUERY = """
query Issues($after: String) {
  issues(first: 50, after: $after) {
    nodes {
      id
      title
      dueDate
      state {
        name
      }
    }
    pageInfo {
      hasNextPage
      endCursor
    }
  }
}
""".strip()

#: A minimal query used only to check reachability (AC/DoD: read-only).
_VIEWER_QUERY = "query { viewer { id } }"


@register_connector
class LinearConnector(BaseConnector):
    """Read-only Linear connector: onboarding tasks (issues) and their
    launch dates (Linear's own `dueDate` field).
    """

    tool = "linear"

    def __init__(self, api_key: Optional[str] = None, company_id: Optional[str] = None) -> None:
        super().__init__()
        self._api_key = api_key
        self._company_id = company_id

    def _headers(self) -> dict:
        # Linear's API key auth is the raw key as the Authorization header
        # value -- no "Bearer " prefix, unlike HubSpot/Stripe.
        return {"Authorization": f"{self._api_key}", "Content-Type": "application/json"}

    async def _post(self, client: httpx.AsyncClient, query: str, variables: Optional[dict] = None) -> dict:
        resp = await client.post(
            _GRAPHQL_URL,
            headers=self._headers(),
            json={"query": query, "variables": variables or {}},
        )
        resp.raise_for_status()
        return resp.json()

    async def test_connection(self) -> bool:
        """A key that can run one read-only query counts as reachable. No
        key configured, a GraphQL `errors` response, or a transport error
        are all treated as unreachable, never a crash.
        """
        if not self._api_key:
            return False
        try:
            async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
                body = await self._post(client, _VIEWER_QUERY)
        except httpx.HTTPError:
            return False
        return "errors" not in body

    def _minimize(self, issue: dict) -> dict:
        """Strip a raw Linear issue down to the account-level,
        non-identifying task fields this connector is allowed to store
        (same discipline as SD-65's Zendesk connector) -- `assignee` and
        `description` are dropped, never read into the returned row.
        """
        state = issue.get("state") or {}
        return {
            "record_type": "task",
            "external_id": str(issue["id"]),
            "title": issue.get("title"),
            "status": state.get("name"),
            "launch_date": issue.get("dueDate"),
        }

    def _store(self, external_id: str, data: dict) -> None:
        if self._company_id is not None:
            upsert_record(self._company_id, self.tool, "task", external_id, data)

    async def fetch_rows(self) -> AsyncGenerator[dict, None]:
        if not self._api_key:
            raise ValueError("No Linear API key configured for this company")

        async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
            after: Optional[str] = None
            while True:
                body = await self._post(client, _ISSUES_QUERY, {"after": after})
                if "errors" in body:
                    raise ValueError(f"Linear API error: {body['errors']}")

                issues_page = body["data"]["issues"]
                for issue in issues_page["nodes"]:
                    row = self._minimize(issue)
                    self._store(row["external_id"], row)
                    yield row

                page_info = issues_page.get("pageInfo") or {}
                if not page_info.get("hasNextPage"):
                    break
                after = page_info.get("endCursor")
