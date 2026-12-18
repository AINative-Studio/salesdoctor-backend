"""SD-02: As Paul, I want to create a company, so that each portfolio
company has its own space.

SD-30 adds `created_at`: this company's own sign-up moment, set once at
creation and never rewritten (code-quality.md: "history is append-only").
No story before SD-30 recorded this timestamp; SD-30's launch-velocity
metric is the first to need a sign-up time to measure against.
"""
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field

from app.auth.ainative_auth import require_ainative_user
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
    return company
