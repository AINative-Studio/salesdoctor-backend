"""SD-52: As a founder, I want to ask AINative for help with a gap, so
that I can get a connector or agent built.

Endpoints:
- POST /companies/{id}/help-requests
- GET  /companies/{id}/help-requests

Acceptance criteria:
- A request form names the gap and the tool.
- The request arrives with the company, requester and gap.
- The founder sees that it was sent.

See app/stores/help_requests.py's module docstring for why the Slack/email
internal-notification decision named on the issue is an explicit,
separately-flagged follow-up here rather than a blocker on this story.

Only a current member of the company may submit or view its help
requests - same fail-closed `_require_company_member` pattern as SD-05's
app/routers/members.py and SD-80a's app/routers/investors.py.
"""
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.auth.ainative_auth import require_ainative_user
from app.stores.companies import companies_store
from app.stores.help_requests import (
    HelpRequest,
    create_help_request,
    list_help_requests,
)
from app.stores.members import members_store

router = APIRouter()


class CreateHelpRequestRequest(BaseModel):
    """AC: "A request form names the gap and the tool." Both are
    required - a request naming only one of the two is not complete."""

    gap: str = Field(min_length=1)
    tool: str = Field(min_length=1)


class HelpRequestList(BaseModel):
    help_requests: list[HelpRequest]


def _get_company_or_404(company_id: str) -> dict:
    company = companies_store.get(company_id)
    if company is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")
    return company


def _require_company_member(company_id: str, user: dict) -> None:
    """Only a member of this company may send or read its help requests.
    Fails closed (403) for anyone else, including an otherwise-
    authenticated AINative user who simply isn't on this company - same
    pattern as SD-05's members.py and SD-80a's investors.py."""
    roster = members_store.get(company_id, {})
    if not any(m["user_id"] == user["user_id"] for m in roster.values()):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "Not a member of this company"
        )


@router.post(
    "/companies/{company_id}/help-requests",
    response_model=HelpRequest,
    status_code=status.HTTP_201_CREATED,
)
async def post_help_request(
    company_id: str,
    body: CreateHelpRequestRequest,
    user: dict = Depends(require_ainative_user),
) -> HelpRequest:
    """Ask AINative for help with a gap (AC: "A request form names the
    gap and the tool"). The response itself carries the company,
    requester and gap (AC: "The request arrives with the company,
    requester and gap") and an explicit "sent" status plus timestamp the
    founder sees immediately (AC: "The founder sees that it was sent")."""
    _get_company_or_404(company_id)
    _require_company_member(company_id, user)

    return create_help_request(
        company_id=company_id,
        requester_user_id=user["user_id"],
        requester_email=user["email"],
        gap=body.gap,
        tool=body.tool,
    )


@router.get(
    "/companies/{company_id}/help-requests",
    response_model=HelpRequestList,
)
async def get_help_requests(
    company_id: str,
    user: dict = Depends(require_ainative_user),
) -> HelpRequestList:
    """Every help request this company has sent (AC: "The founder sees
    that it was sent" - confirmed again on any later read, not just the
    create response). Scoped strictly by company_id - never reachable via
    another company's id (row-level security)."""
    _get_company_or_404(company_id)
    _require_company_member(company_id, user)

    return HelpRequestList(help_requests=list_help_requests(company_id))
