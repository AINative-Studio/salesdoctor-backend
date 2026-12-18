"""SD-48: As a salesperson, I want a draft follow-up after a call, so
that I reply fast.

Endpoint: POST /companies/{id}/alerts/{alert_id}/draft

See app/stores/alert_drafts.py's module docstring for the full scope,
reuse note, and governance explanation for the AC "No code path can send
it."

This router exposes exactly two verbs on this path -- POST (create a
draft) and GET (list drafts) -- and nothing else. There is no PATCH,
PUT, or DELETE here, and no "/send" sibling path: structurally, nothing
reachable through this router can mark a draft delivered or transmit it
anywhere.
"""
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from app.auth.ainative_auth import require_ainative_user
from app.connectors.chat_completions import ChatCompletionsError
from app.stores.alert_drafts import AlertDraft, draft_follow_up, list_drafts
from app.stores.alerts import get_alert
from app.stores.companies import companies_store

router = APIRouter()


class AlertDraftListResponse(BaseModel):
    drafts: list[AlertDraft]


def _require_company(company_id: str) -> None:
    if company_id not in companies_store:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")


def _require_alert(company_id: str, alert_id: str):
    alert = get_alert(company_id, alert_id)
    if alert is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Alert not found")
    return alert


@router.post(
    "/companies/{company_id}/alerts/{alert_id}/draft",
    response_model=AlertDraft,
    status_code=status.HTTP_201_CREATED,
)
async def post_alert_draft(
    company_id: str,
    alert_id: str,
    user: dict = Depends(require_ainative_user),
) -> AlertDraft:
    """Draft a follow-up for this company's own alert (AC: "A draft is
    written and shown for review."). Scoped strictly by company_id +
    alert_id -- an alert belonging to another company 404s here, same as
    an unknown alert_id.
    """
    _require_company(company_id)
    alert = _require_alert(company_id, alert_id)

    try:
        return await draft_follow_up(alert)
    except ChatCompletionsError as exc:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, f"Drafting service unavailable: {exc}"
        ) from exc


@router.get(
    "/companies/{company_id}/alerts/{alert_id}/draft",
    response_model=AlertDraftListResponse,
)
async def get_alert_drafts(
    company_id: str,
    alert_id: str,
    user: dict = Depends(require_ainative_user),
) -> AlertDraftListResponse:
    _require_company(company_id)
    _require_alert(company_id, alert_id)
    return AlertDraftListResponse(drafts=list_drafts(company_id, alert_id))
