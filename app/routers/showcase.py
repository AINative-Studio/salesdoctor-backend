"""SD-55: As a developer, I want the "Built on ZeroDB" feed, so that we
can show which feature powers which screen.

Endpoint: GET /showcase/features

"Code to reuse" on the SD-55 issue: none found — static/semi-static
feed, built new.

This is global product content (which ZeroDB feature powers which
screen in this app), not per-company data — there is no tenant scope to
apply, so unlike every other data endpoint in this app it does not take
or filter by a company_id. It still requires AINative auth like every
other endpoint, it is simply not scoped further once authenticated.
"""
from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.auth.ainative_auth import require_ainative_user

router = APIRouter()


class ZeroDbFeature(BaseModel):
    feature: str
    screen: str
    description: str


class ShowcaseFeaturesResponse(BaseModel):
    features: list[ZeroDbFeature]


# Static feed: each ZeroDB feature this app is built on, paired with the
# screen it powers. Semi-static by design per the issue — update this
# list as new ZeroDB-backed screens ship; no business logic or
# computation involved (DoD: "No AI arithmetic").
ZERODB_FEATURES: list[ZeroDbFeature] = [
    ZeroDbFeature(
        feature="ZeroDB Vector Search",
        screen="Company Dashboard",
        description="Powers semantic search over a company's synced CRM and revenue data.",
    ),
    ZeroDbFeature(
        feature="ZeroDB Memory",
        screen="KPI Trend Modal",
        description="Stores and serves each company's multi-week KPI history.",
    ),
    ZeroDbFeature(
        feature="ZeroDB Row-Level Security",
        screen="Connections & Sync Runs",
        description="Keeps every company's connector credentials and sync history scoped to that company only.",
    ),
]


@router.get("/showcase/features", response_model=ShowcaseFeaturesResponse)
async def get_showcase_features(
    user: dict = Depends(require_ainative_user),
) -> ShowcaseFeaturesResponse:
    """The "Built on ZeroDB" feed (AC: "The feed lists each ZeroDB
    feature with the screen it powers"). Global, static content — same
    response for every authenticated user, by design (DoD row-level-
    security check: proven in tests/test_showcase_features.py by
    comparing the response across two different authenticated users).
    """
    return ShowcaseFeaturesResponse(features=ZERODB_FEATURES)
