"""SD-84: As Paul, I want private coach notes per company, so that my
advice stays mine.

Acceptance criteria (issue #91):
- A note is visible only to Right Side Capital.
- A company cannot read it.

Endpoints (from docs/api-endpoints.md's SD-84 row, under the same
`/portfolio` namespace SD-82's cross-company investor endpoints use):
- GET  /portfolio/companies/{id}/notes
- POST /portfolio/companies/{id}/notes

Access model: Right Side Capital is realized the same way SD-81 proved it
— Paul reads as a live invited investor on that one company via SD-80a's
invite roster (`app.stores.investors.is_active_investor`), not through a
separate global "coach" identity. `can_read_notes`
(`app/stores/coach_notes.py`) checks exactly that and nothing else: a
company member, including the owner, gets 403 on both endpoints, even
though members can read every other "numbers" endpoint in this repo.
This is the deliberate inversion the issue calls for, not an oversight.

Row-level security: notes are looked up strictly by company_id, and
`tests/test_coach_notes.py`'s dedicated RLS test proves a note written on
company A is never reachable through company B's id.
"""
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.auth.ainative_auth import require_ainative_user
from app.stores.coach_notes import can_read_notes, coach_notes_store
from app.stores.companies import companies_store

router = APIRouter(prefix="/portfolio")


class CoachNote(BaseModel):
    id: str
    company_id: str
    author_email: str
    text: str


class CoachNoteList(BaseModel):
    notes: list[CoachNote]


class CreateCoachNoteRequest(BaseModel):
    text: str = Field(min_length=1)


def _require_company(company_id: str) -> None:
    if company_id not in companies_store:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")


def _require_right_side_capital(company_id: str, user: dict) -> None:
    """Fails closed (403) for anyone who is not a live invited investor on
    this exact company — explicitly including a current company member,
    which is the inversion this story calls for."""
    if not can_read_notes(company_id, user["email"]):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Only an active invited investor may access coach notes for this company",
        )


@router.get("/companies/{company_id}/notes", response_model=CoachNoteList)
async def list_coach_notes(
    company_id: str,
    user: dict = Depends(require_ainative_user),
) -> CoachNoteList:
    _require_company(company_id)
    _require_right_side_capital(company_id, user)

    notes = coach_notes_store.get(company_id, {})
    return CoachNoteList(notes=list(notes.values()))


@router.post(
    "/companies/{company_id}/notes",
    response_model=CoachNote,
    status_code=status.HTTP_201_CREATED,
)
async def create_coach_note(
    company_id: str,
    body: CreateCoachNoteRequest,
    user: dict = Depends(require_ainative_user),
) -> CoachNote:
    _require_company(company_id)
    _require_right_side_capital(company_id, user)

    note_id = str(uuid.uuid4())
    note = CoachNote(
        id=note_id,
        company_id=company_id,
        author_email=user["email"],
        text=body.text,
    )
    coach_notes_store.setdefault(company_id, {})[note_id] = note.model_dump()
    return note
