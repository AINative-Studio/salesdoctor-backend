"""SD-56: As a partner, I want a build log, so that dates, hours and
results are on record from day one.

Endpoint: GET /build-log

"Code to reuse" on the SD-56 issue: none found — build new. This is
global delivery content, not per-company data (same shape as SD-55's
GET /showcase/features in app/routers/showcase.py): there is no
company_id to scope this endpoint by.
"""
from fastapi import APIRouter, Depends

from app.auth.ainative_auth import require_ainative_user
from app.stores.build_log import BuildLog, get_build_log

router = APIRouter()


@router.get("/build-log", response_model=BuildLog)
async def get_build_log_endpoint(
    user: dict = Depends(require_ainative_user),
) -> BuildLog:
    """Each milestone's start, finish, hours and what was built, plus
    the weekly-report switchover's before/after times (AC). Global,
    static-by-entry content — same response for every authenticated
    user, by design (DoD row-level-security check: proven in
    tests/test_build_log.py by comparing the response across two
    different authenticated users).
    """
    return get_build_log()
