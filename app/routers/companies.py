"""SD-02: As Paul, I want to create a company, so that each portfolio
company has its own space.

SD-30 adds `created_at`: this company's own sign-up moment, set once at
creation and never rewritten (code-quality.md: "history is append-only").
No story before SD-30 recorded this timestamp; SD-30's launch-velocity
metric is the first to need a sign-up time to measure against.

SD-03: As a team member, I want to see only my own company, so that I
never see another company's data. `GET /companies` lists only the
companies the caller belongs to (per members_store); `GET /companies/{id}`
404s for any company the caller does not belong to -- never 403, so a
foreign company's mere existence is never revealed.

This pairs with SD-04: both GET endpoints read through
app/db/companies_repo.py, which re-proves each read against a real
Postgres row-level-security policy (app/db/rls_schema.py) rather than
trusting the membership check alone. If that RLS policy were ever removed,
tests/test_companies_cross_tenant_rls.py would start failing even though
the application-level membership check below still runs -- the DB-layer
guarantee is not redundant with it.
"""
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.auth.ainative_auth import require_ainative_user
from app.db.companies_repo import (
    CompaniesDatabaseUnavailable,
    create_company as create_company_row,
    get_company_for_tenant,
    list_companies_for_tenant,
)
from app.stores.companies import companies_store
from app.stores.members import members_store

router = APIRouter()


class CreateCompanyRequest(BaseModel):
    name: str = Field(min_length=1)


class Company(BaseModel):
    id: str
    name: str
    owner_user_id: str
    owner_email: str
    created_at: datetime


class CompanyList(BaseModel):
    companies: list[Company]


def _companies_this_user_belongs_to(user_id: str) -> list[str]:
    """Every company_id where `user_id` appears in that company's member
    roster -- the membership list SD-03's GET endpoints scope to."""
    return [
        company_id
        for company_id, roster in members_store.items()
        if any(m["user_id"] == user_id for m in roster.values())
    ]


@router.post("/companies", response_model=Company, status_code=status.HTTP_201_CREATED)
async def create_company(
    body: CreateCompanyRequest,
    user: dict = Depends(require_ainative_user),
) -> Company:
    company = Company(
        id=str(uuid.uuid4()),
        name=body.name,
        owner_user_id=user["user_id"],
        owner_email=user["email"],
        created_at=datetime.now(timezone.utc),
    )
    companies_store[company.id] = company.model_dump()

    # SD-05: the creator is the company's first member, as Executive — the
    # CEO/owner role in the fixed Sales-Doctor role enum.
    member_id = str(uuid.uuid4())
    members_store[company.id] = {
        member_id: {
            "id": member_id,
            "user_id": user["user_id"],
            "email": user["email"],
            "role": "Executive",
        }
    }

    # SD-04: mirror the write into the real, RLS-backed table so SD-03's
    # GET endpoints below have a row to read. Best-effort: when no real
    # Postgres is configured (e.g. an ordinary unit-test run with no
    # DATABASE_URL), company creation itself must not fail — only the new
    # GET endpoints require the database, and they report that plainly
    # (503) rather than pretending to succeed.
    try:
        create_company_row(
            company_id=company.id,
            name=company.name,
            owner_user_id=company.owner_user_id,
            owner_email=company.owner_email,
        )
    except CompaniesDatabaseUnavailable:
        pass

    return company


@router.get("/companies", response_model=CompanyList)
async def list_my_companies(
    user: dict = Depends(require_ainative_user),
) -> CompanyList:
    """SD-03: a person lists only the companies they belong to. Each
    candidate id (from members_store) is re-read through
    list_companies_for_tenant, which scopes a real Postgres RLS session to
    that one id — a stale or tampered membership row can never surface a
    company this caller does not actually have a DB-layer right to read.
    """
    candidate_ids = _companies_this_user_belongs_to(user["user_id"])
    try:
        rows = list_companies_for_tenant(candidate_ids)
    except CompaniesDatabaseUnavailable:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "Companies database unavailable"
        )
    return CompanyList(companies=[Company(**row) for row in rows])


@router.get("/companies/{company_id}", response_model=Company)
async def get_company(
    company_id: str,
    user: dict = Depends(require_ainative_user),
) -> Company:
    """SD-03: requesting a company the caller does not belong to returns
    404, identical to requesting a company_id that does not exist at all
    — never 403, so a foreign company's existence is never leaked.
    """
    if company_id not in _companies_this_user_belongs_to(user["user_id"]):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")
    try:
        row = get_company_for_tenant(company_id)
    except CompaniesDatabaseUnavailable:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "Companies database unavailable"
        )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")
    return Company(**row)
