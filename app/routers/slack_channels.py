"""SD-57: As an owner, I want to connect Slack, so that moves reach
people there.

Endpoints:
- GET /companies/{id}/connections/slack/approved-channels
- PUT /companies/{id}/connections/slack/approved-channels

AC: "It reads only approved private channels." The platform's existing
connect endpoints (SD-08's credential vault, via
app/routers/connections.py) have no allow-list concept at all — per the
gap analysis, "no existing enforcement point found." These two endpoints
are that new enforcement point: an owner names which of their company's
private Slack channels SlackConnector (app/connectors/slack.py) is
allowed to read. A channel id never put here is never read — fetch_rows()
does not even call conversations.history for it. Scoped strictly by
company_id, same row-level isolation as every other company-scoped store
in this service (app/stores/companies.py, app/stores/cleaning_rules.py).

Replacing the whole set on every PUT (rather than add/remove-one
endpoints) matches this repo's existing cleaning-rules convention
(app/routers/cleaning_rules.py's PUT) — simplest shape the one acceptance
criterion here actually requires.
"""
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.auth.ainative_auth import require_ainative_user
from app.stores.companies import companies_store
from app.stores.slack_channel_allowlist import (
    approved_channels_for_company,
    set_approved_channels,
)

router = APIRouter()


class ApprovedChannelsResponse(BaseModel):
    channel_ids: list[str]


class SetApprovedChannelsRequest(BaseModel):
    channel_ids: list[str] = Field(default_factory=list)


def _require_company(company_id: str) -> None:
    if company_id not in companies_store:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")


@router.get(
    "/companies/{company_id}/connections/slack/approved-channels",
    response_model=ApprovedChannelsResponse,
)
async def get_approved_channels(
    company_id: str,
    user: dict = Depends(require_ainative_user),
) -> ApprovedChannelsResponse:
    _require_company(company_id)
    return ApprovedChannelsResponse(
        channel_ids=sorted(approved_channels_for_company(company_id))
    )


@router.put(
    "/companies/{company_id}/connections/slack/approved-channels",
    response_model=ApprovedChannelsResponse,
)
async def put_approved_channels(
    company_id: str,
    body: SetApprovedChannelsRequest,
    user: dict = Depends(require_ainative_user),
) -> ApprovedChannelsResponse:
    """Replace this company's entire approved-channel set.

    Scoped strictly by company_id so one company's approved channels are
    never reachable, or overwritable, through another company's id
    (row-level isolation).
    """
    _require_company(company_id)
    approved = set_approved_channels(company_id, body.channel_ids)
    return ApprovedChannelsResponse(channel_ids=sorted(approved))
