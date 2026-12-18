"""In-process moves store, keyed by company_id.

SD-33/SD-34 scope: give each company a place to hold its "Today's Moves" —
one dict per company, same deliberate in-memory scope as
app/stores/companies.py (SD-02), app/stores/members.py (SD-05) and
app/stores/kpi_history.py (SD-22), ahead of SD-04's real dedicated-Postgres
RLS table.

A "move" here is a generic, already-scored recommendation: which role it is
for, which KPI it links back to, and an urgency_score that decides its
place in the ranking. This store does not decide *what* a company's moves
are or *how* urgent one is — per the SD-33 issue's own "Code to reuse" note
("Non-trivial ranking algorithm disguised as a simple list — needs a
defined urgency score across heterogeneous move types"), the heterogeneous
move types (an alert from SD-36, an Account Health flag from SD-35, a
missed goal from SD-24) each carry their own domain logic for what counts
as urgent, and none of those producer stories has landed yet. Same
sequencing as kpi_history.py shipping ahead of SD-19: this store only needs
a place to hold a (company, role) -> [Move] list once some other story
computes one, plus a deterministic, non-AI way to rank and cap what is
returned. Swapping this dict for a real table is SD-04's job, not SD-33's.

Ranking is purely mechanical: highest urgency_score first; ties broken by
earliest created_at (the longer a move has been waiting, the more urgent it
is, all else equal) so the ordering is always deterministic, never dependent
on dict/insertion order and never an AI judgment call (DoD: "No AI
arithmetic").
"""
import uuid
from datetime import datetime, timezone
from typing import Dict, List

from pydantic import BaseModel, Field


class Move(BaseModel):
    """One recommended action for one role at one company."""

    id: str
    company_id: str
    role: str
    kpi: str
    title: str
    urgency_score: float
    done: bool = False
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


# company_id -> {move_id: Move}
moves_store: Dict[str, Dict[str, Move]] = {}


def record_move(
    company_id: str,
    role: str,
    kpi: str,
    title: str,
    urgency_score: float,
) -> Move:
    """Add one move for one company. Never overwrites an existing move —
    only ever appends a new one, same append-style convention as
    kpi_history.record_reading."""
    move = Move(
        id=str(uuid.uuid4()),
        company_id=company_id,
        role=role,
        kpi=kpi,
        title=title,
        urgency_score=urgency_score,
    )
    moves_store.setdefault(company_id, {})[move.id] = move
    return move


def get_move(company_id: str, move_id: str) -> Move | None:
    """One company's move by id, or None if it doesn't exist for that
    company. Scoped strictly by company_id — a move_id that belongs to a
    different company is never returned (row-level security; SD-34)."""
    return moves_store.get(company_id, {}).get(move_id)


def set_move_done(company_id: str, move_id: str, done: bool) -> Move | None:
    """Toggle one move's done state (SD-34 AC: 'Checking a move updates it
    for the whole team'). `done` is a single field on the shared move
    record, not per-viewer state, so this write is immediately visible to
    every subsequent read of this move, by anyone. Returns the updated
    move, or None if no such move exists for this company."""
    move = get_move(company_id, move_id)
    if move is None:
        return None
    move.done = done
    return move


def moves_for_role(company_id: str, role: str, limit: int = 5) -> List[Move]:
    """This company's moves for one role, most urgent first, capped at
    `limit` (AC: "Each role sees at most five moves, most urgent first").
    Scoped strictly by company_id — never reachable via another company's
    id. Returns an empty list for a role with no moves yet (not an error —
    absence of moves is a valid, empty state, same as kpi_history's empty
    series for a KPI with no readings)."""
    company_moves = moves_store.get(company_id, {}).values()
    role_moves = [m for m in company_moves if m.role == role]
    role_moves.sort(key=lambda m: (-m.urgency_score, m.created_at))
    return role_moves[:limit]
