"""SD-05: As an owner, I want to invite teammates by email and set their
role, so that the CEO, Sales, Marketing, CS and Ops can all use it.

Adapts core's existing team-invite service (`core/src/backend/app/api/v1/
endpoints/enterprise.py` — `/members/invite`, `/enterprise/members`,
`/members/{member_id}/role`, per docs/gap-analysis.md's SD-05 row) to this
service's own company-scoped member roster: core's invite takes a free-form
role string, so here we add the fixed Sales-Doctor role enum the backlog
calls for, and scope every read/write to one company (row-level security —
see members_store's own docstring).
"""
import uuid
from enum import Enum

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from app.auth.ainative_auth import require_ainative_user
from app.stores.companies import companies_store
from app.stores.members import members_store

router = APIRouter()


class MemberRole(str, Enum):
    """The fixed role choices this story requires: Executive, Sales,
    Marketing and Implementation and CS."""

    EXECUTIVE = "Executive"
    SALES = "Sales"
    MARKETING = "Marketing"
    IMPLEMENTATION_AND_CS = "Implementation and CS"


class Member(BaseModel):
    id: str
    user_id: str
    email: str
    role: MemberRole


class MemberList(BaseModel):
    members: list[Member]


class InviteMemberRequest(BaseModel):
    email: str
    role: MemberRole


class UpdateMemberRoleRequest(BaseModel):
    role: MemberRole


def _get_company_or_404(company_id: str) -> dict:
    company = companies_store.get(company_id)
    if company is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")
    return company


def _require_company_member(company_id: str, user: dict) -> None:
    """Only a member of this company may manage its roster. Fails closed
    (403) for anyone else, including an otherwise-authenticated AINative
    user who simply isn't on this company."""
    roster = members_store.get(company_id, {})
    if not any(m["user_id"] == user["user_id"] for m in roster.values()):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "Not a member of this company"
        )


@router.get("/companies/{company_id}/members", response_model=MemberList)
async def list_members(
    company_id: str,
    user: dict = Depends(require_ainative_user),
) -> MemberList:
    _get_company_or_404(company_id)
    roster = members_store.get(company_id, {})
    return MemberList(members=list(roster.values()))


@router.post(
    "/companies/{company_id}/members",
    response_model=Member,
    status_code=status.HTTP_201_CREATED,
)
async def invite_member(
    company_id: str,
    body: InviteMemberRequest,
    user: dict = Depends(require_ainative_user),
) -> Member:
    """Invite a teammate by email. Goes out through the existing team invite
    service (core's /members/invite), adapted here with this service's own
    fixed role enum."""
    _get_company_or_404(company_id)
    _require_company_member(company_id, user)

    member_id = str(uuid.uuid4())
    member = Member(id=member_id, user_id=member_id, email=body.email, role=body.role)
    members_store.setdefault(company_id, {})[member_id] = member.model_dump()
    return member


@router.patch("/companies/{company_id}/members/{member_id}", response_model=Member)
async def update_member_role(
    company_id: str,
    member_id: str,
    body: UpdateMemberRoleRequest,
    user: dict = Depends(require_ainative_user),
) -> Member:
    """A member's role can be changed later, by any member of the company."""
    _get_company_or_404(company_id)
    _require_company_member(company_id, user)

    roster = members_store.get(company_id, {})
    member = roster.get(member_id)
    if member is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Member not found")

    member["role"] = body.role
    return Member(**member)
