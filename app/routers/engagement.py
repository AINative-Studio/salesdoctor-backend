"""SD-54: As Paul, I want to see which companies asked for help, so that
follow-up is warm.

Acceptance criteria (issue #56):
- A list shows company, request and date.
- A company sees only its own requests.

Endpoint:
- GET /engagement/help-requests

"Code to reuse" on the issue says "None found. Build new. Filtered list
with RLS already required elsewhere (SD-04)." SD-52 (issue #54) has since
merged (PR #167, `app/stores/help_requests.py`) -- re-verified present and
unchanged on `main` before this story started. This endpoint is a thin
cross-company read layer over that already-proven store, reusing
`help_requests_store`/`list_help_requests` as-is; it adds no new
help-request field or shape of its own.

Access model -- this is explicitly Paul's cross-company ADMIN view (the
issue's own framing: "AINative and Paul see which companies asked for
help"), not the founder-facing single-company read SD-52 already built
at `GET /companies/{id}/help-requests`. Every other cross-tenant
Paul/admin read in this repo (SD-80a/81/82a/84 --
app/routers/kpi_trend.py, app/routers/portfolio.py,
app/routers/coach_notes.py) realizes "Paul" the same way: a live invited
investor via SD-80a's invite roster
(`app.stores.investors.is_active_investor` /
`companies_invited_into`), never a separate global "is_admin" flag --
there is no such flag anywhere in this codebase, and inventing one here
would be a new, un-reviewed authorization primitive rather than reuse of
an already-proven pattern. This endpoint follows that same precedent:
the list is scoped to exactly the companies that have a live invitation
for the calling identity (`companies_invited_into`), the identical
mechanism `GET /portfolio` and `GET /portfolio/trends` already use to
fan a single caller's view out across companies safely.

Row-level security: the AC's "a company sees only its own requests" is
the same live-checked-every-call guarantee `companies_invited_into`
already gives `GET /portfolio`/`GET /portfolio/trends` -- a company's
help requests appear in this list only while that company currently
invites the caller, and revoking that invitation drops the company's
requests from the very next request (no caching). A plain company
member who holds no investor invitation anywhere gets a valid empty
list here, not their own company's requests -- this endpoint is the
admin fan-out view, not a member's own read path. See
tests/test_engagement_help_requests.py, written first.
"""
from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.auth.ainative_auth import require_ainative_user
from app.stores.help_requests import HelpRequestStatus, list_help_requests
from app.stores.investors import companies_invited_into

router = APIRouter(prefix="/engagement")


class EngagementHelpRequest(BaseModel):
    """One row in Paul's cross-company help-request list (AC: "A list
    shows company, request and date"). `company_name` is included
    alongside `company_id` so the list is readable without a second
    lookup; `gap`/`tool` together are "the request", `sent_at` is "the
    date"."""

    help_request_id: str
    company_id: str
    company_name: str
    gap: str
    tool: str
    status: HelpRequestStatus
    sent_at: str


class EngagementHelpRequestList(BaseModel):
    help_requests: list[EngagementHelpRequest]


@router.get("/help-requests", response_model=EngagementHelpRequestList)
async def get_engagement_help_requests(
    user: dict = Depends(require_ainative_user),
) -> EngagementHelpRequestList:
    """Every help request from every company that currently has a live
    invitation for the calling identity's email (AC: "a company sees
    only its own requests" -- re-derived fresh on every call, same
    guarantee `companies_invited_into` already proves for
    `GET /portfolio`). A caller with zero invitations -- including a
    plain company member who is not also an invited investor anywhere --
    gets a valid empty list, not an error."""
    rows: list[EngagementHelpRequest] = []
    for company in companies_invited_into(user["email"]):
        for help_request in list_help_requests(company["id"]):
            rows.append(
                EngagementHelpRequest(
                    help_request_id=help_request.id,
                    company_id=company["id"],
                    company_name=company["name"],
                    gap=help_request.gap,
                    tool=help_request.tool,
                    status=help_request.status,
                    sent_at=help_request.sent_at.isoformat().replace("+00:00", "Z"),
                )
            )
    rows.sort(key=lambda r: r.sent_at)
    return EngagementHelpRequestList(help_requests=rows)
