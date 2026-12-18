"""SD-80a: As an owner, I want to invite my investor and remove their
access at any time, so that sharing is mine to control.

Narrowed scope per docs/gap-analysis.md's "Proposed splits" section — see
that doc's SD-80a entry and the issue #87 comment recording it. The
original SD-80 (3pts) bundled this invite/revoke access model with a
separate, harder problem (per-section visibility scoping, SD-80b, 2pts,
depends on this). "Code to reuse" on the issue says "Build new. None
found" — confirmed again here: no scoped-sharing mechanism (an outside
party reading one company's data by invitation, not by being a member of
it) exists anywhere in this repo or in core.

Endpoints (this story's slice of the original four SD-80 endpoints — the
PATCH endpoint for toggling section visibility is SD-80b's, not built
here):
- POST   /companies/{id}/investors              invite by email
- GET    /companies/{id}/investors               list this company's investors
- DELETE /companies/{id}/investors/{investor_id} revoke, effective immediately

Row-level security note: this is the *inverted* tenant case the gap
analysis calls out (SD-80/82/84) — an investor is explicitly meant to read
across a company boundary by invitation, which is the opposite of the
normal single-tenant pattern SD-04 tests for. This story does not yet add
a cross-company read endpoint (that's SD-82b's portfolio list); it only
proves the invite/revoke model itself is scoped correctly: one company's
investor roster is never visible through another company's id, and
revocation is checked live via `is_active_investor`, not cached from
invite time (test_investors.py's dedicated RLS test).

Only a current member of the company may invite or revoke an investor —
same "_require_company_member" fail-closed pattern as SD-05's
app/routers/members.py.
"""
import re
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, field_validator

from app.auth.ainative_auth import require_ainative_user
from app.stores.companies import companies_store
from app.stores.investors import investors_store
from app.stores.members import members_store

router = APIRouter()

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class Investor(BaseModel):
    id: str
    email: str
    invited_by_user_id: str


class InvestorList(BaseModel):
    investors: list[Investor]


class InviteInvestorRequest(BaseModel):
    email: str

    @field_validator("email")
    @classmethod
    def _validate_email(cls, value: str) -> str:
        if not _EMAIL_RE.match(value):
            raise ValueError("Not a valid email address")
        return value


def _get_company_or_404(company_id: str) -> dict:
    company = companies_store.get(company_id)
    if company is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")
    return company


def _require_company_member(company_id: str, user: dict) -> None:
    """Only a member of this company may manage its investor roster.
    Fails closed (403) for anyone else, including an otherwise-
    authenticated AINative user who simply isn't on this company — same
    pattern as SD-05's members.py."""
    roster = members_store.get(company_id, {})
    if not any(m["user_id"] == user["user_id"] for m in roster.values()):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "Not a member of this company"
        )


@router.get("/companies/{company_id}/investors", response_model=InvestorList)
async def list_investors(
    company_id: str,
    user: dict = Depends(require_ainative_user),
) -> InvestorList:
    _get_company_or_404(company_id)
    roster = investors_store.get(company_id, {})
    return InvestorList(investors=list(roster.values()))


@router.post(
    "/companies/{company_id}/investors",
    response_model=Investor,
    status_code=status.HTTP_201_CREATED,
)
async def invite_investor(
    company_id: str,
    body: InviteInvestorRequest,
    user: dict = Depends(require_ainative_user),
) -> Investor:
    """Invite an investor by email, scoped to this one company. This does
    not yet decide what an invited investor can see (SD-80b); it only
    establishes that they are invited at all."""
    _get_company_or_404(company_id)
    _require_company_member(company_id, user)

    investor_id = str(uuid.uuid4())
    investor = Investor(
        id=investor_id,
        email=body.email,
        invited_by_user_id=user["user_id"],
    )
    investors_store.setdefault(company_id, {})[investor_id] = investor.model_dump()
    return investor


@router.delete(
    "/companies/{company_id}/investors/{investor_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def revoke_investor(
    company_id: str,
    investor_id: str,
    user: dict = Depends(require_ainative_user),
) -> None:
    """Revoke access at any time (AC). Deletes the row outright rather than
    soft-deleting + a status flag, so `is_active_investor` reflects the
    revocation immediately on the very next read — no caching, no delay."""
    _get_company_or_404(company_id)
    _require_company_member(company_id, user)

    roster = investors_store.get(company_id, {})
    if investor_id not in roster:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Investor not found")

    del roster[investor_id]
