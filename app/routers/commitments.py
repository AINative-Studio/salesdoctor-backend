"""SD-90: As a company, I want the coach to remember what we agreed, so
that follow-through is tracked.

Acceptance criteria (issue #97):
- Commitments are saved and listed.
- They can be recalled by date.

Endpoints:
- GET  /companies/{id}/commitments
- POST /companies/{id}/commitments

Access model: a commitment is a normal company "numbers" read/write --
any current member or a live invited investor may read it, same model
SD-81 proved for KPI trends (`app.stores.investors.can_read_company`,
see app/routers/kpi_trend.py). This is NOT the SD-84 coach-notes
inversion (investor-only, member-denied): commitments are the whole
team's shared record of what was agreed, not Right Side Capital's
private notes about the company.

See app/stores/commitments.py and app/connectors/zeromemory_client.py
for the store shape and the ZeroMemory mirror call respectively.
"""
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from app.auth.ainative_auth import require_ainative_user
from app.connectors import zeromemory_client
from app.stores.commitments import Commitment, commitments_for_company, record_commitment
from app.stores.companies import companies_store
from app.stores.investors import can_read_company
from app.stores.members import members_store

router = APIRouter()


class CreateCommitmentRequest(BaseModel):
    text: str = Field(min_length=1)
    agreed_date: date


class CommitmentList(BaseModel):
    commitments: list[Commitment]


def _require_company(company_id: str) -> None:
    if company_id not in companies_store:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")


def _require_member_or_active_investor(company_id: str, user: dict) -> None:
    """Same access rule SD-81 established for a company's numbers: a
    current member or a live invited investor may read; anyone else
    fails closed (403)."""
    roster = members_store.get(company_id, {})
    if not can_read_company(company_id, user["email"], roster):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Not a member of this company or an active invited investor",
        )


@router.post(
    "/companies/{company_id}/commitments",
    response_model=Commitment,
    status_code=status.HTTP_201_CREATED,
)
async def create_commitment(
    company_id: str,
    body: CreateCommitmentRequest,
    user: dict = Depends(require_ainative_user),
) -> Commitment:
    """AC: 'Commitments are saved and listed.' Also mirrors the
    commitment into core's real ZeroMemory via remember() (the issue's
    own "the coach remembers" framing) -- a failed mirror never loses the
    commitment itself, which is always saved locally regardless
    (code-quality.md: a remote call's failure must never silently lose
    the caller's own record)."""
    _require_company(company_id)
    _require_member_or_active_investor(company_id, user)

    mirrored = True
    try:
        await zeromemory_client.remember(
            content=body.text,
            entity_id=company_id,
            namespace=f"project:{company_id}",
            tags=["commitment"],
            metadata={"agreed_date": body.agreed_date.isoformat(), "company_id": company_id},
        )
    except zeromemory_client.ZeroMemoryError:
        mirrored = False

    return record_commitment(
        company_id=company_id,
        text=body.text,
        agreed_date=body.agreed_date,
        recorded_by_email=user["email"],
        zeromemory_mirrored=mirrored,
    )


@router.get("/companies/{company_id}/commitments", response_model=CommitmentList)
async def list_commitments(
    company_id: str,
    agreed_date: date | None = Query(None, description="Recall commitments agreed on exactly this date."),
    agreed_from: date | None = Query(None, description="Recall commitments agreed on or after this date."),
    agreed_to: date | None = Query(None, description="Recall commitments agreed on or before this date."),
    user: dict = Depends(require_ainative_user),
) -> CommitmentList:
    """AC: 'Commitments are saved and listed' + 'They can be recalled by
    date.' Scoped strictly by company_id (row-level security): one
    company's commitments are never reachable through another company's
    id."""
    _require_company(company_id)
    _require_member_or_active_investor(company_id, user)

    commitments = commitments_for_company(
        company_id,
        agreed_date=agreed_date,
        agreed_from=agreed_from,
        agreed_to=agreed_to,
    )
    return CommitmentList(commitments=commitments)
