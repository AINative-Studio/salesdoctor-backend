"""In-process build-log store.

SD-56 scope only: a project-level (not per-company) record of dates,
hours and results, kept from day one — mirrors `docs/build-log.md`,
which is the authoritative, hand-maintained source this list is
transcribed from. This is global delivery content, not tenant data
(same deliberate scope as app/routers/showcase.py's SD-55 feed), so
there is no company_id to key this store by and no RLS table to swap it
for later.

Accuracy here depends on disciplined manual data entry when a milestone
is recorded — a process risk, not a code risk (per the SD-56 issue's own
"Code to reuse" note) — so this module intentionally computes nothing
(DoD: "No AI arithmetic"): hours are recorded as entered, never derived
from start/finish timestamps.
"""
from __future__ import annotations

from typing import List, Optional

from pydantic import BaseModel


class BuildLogMilestone(BaseModel):
    """One recorded milestone (AC: "Each milestone records start,
    finish, hours and what was built.").

    `start` and `finish` are free-form date/time strings (matching how
    `docs/build-log.md` records them, e.g. "2026-12-17") rather than a
    strict datetime type, since not every historical entry has a
    finer-grained timestamp than a date.

    `hours` is `None`, not 0, for a milestone `docs/build-log.md` itself
    records as "not separately timed" — a value that could not be
    computed must show as missing, never be guessed at or silently
    zeroed (per .ainative/rules/code-quality.md's data standards). Only
    an hours figure the source doc actually states is recorded here.
    """

    name: str
    start: str
    finish: str
    hours: Optional[float]
    what_was_built: str


class WeeklyReportSwitchover(BaseModel):
    """Before/after times for the weekly-report switchover (AC: "Before
    and after times for the weekly report are recorded.")."""

    before: str
    after: str


class BuildLog(BaseModel):
    milestones: List[BuildLogMilestone]
    weekly_report_switchover: WeeklyReportSwitchover


# Transcribed from docs/build-log.md (the hand-maintained source of
# record) as of this story's build — update that file first, then this
# list, when a new milestone is recorded. Every field below is taken
# verbatim from that doc; none of it is invented here.
MILESTONES: List[BuildLogMilestone] = [
    BuildLogMilestone(
        name="Phase 1: Gap analysis",
        start="2026-12-17",
        finish="2026-12-17",
        hours=None,  # doc: "not separately timed"; wall-clock "under 30 minutes"
        what_was_built=(
            "Full gap analysis of all 97 backlog stories against real code in "
            "smb-dash, ledger, ZeroPipeline, service-os and AINative core."
        ),
    ),
    BuildLogMilestone(
        name="Phase 1: Corrections and restructure",
        start="2026-12-17",
        finish="2026-12-17",
        hours=None,  # doc: "not separately timed"; wall-clock "under 20 minutes"
        what_was_built=(
            "Restructured the gap analysis into per-sprint tables, fixed the "
            "summary counts, and added a Proposed splits section."
        ),
    ),
    BuildLogMilestone(
        name="Phase 3: Backlog loaded as GitHub issues",
        start="2026-12-17",
        finish="2026-12-17",
        hours=None,  # doc: "not separately timed"; wall-clock "under 25 minutes"
        what_was_built=(
            "Created labels, milestones and all 97 backlog stories as GitHub "
            "issues, each with acceptance criteria, points, endpoints and a "
            "definition of done."
        ),
    ),
]

# Before/after times for the weekly-report switchover (AC). SD-17's
# paste-a-weekly-report story has landed but no company has actually
# pasted a report through the real switchover yet, so there is no real
# before/after time to report — "Not yet recorded" states that
# explicitly instead of fabricating a timestamp.
WEEKLY_REPORT_SWITCHOVER = WeeklyReportSwitchover(
    before="Not yet recorded — no weekly-report switchover has happened yet",
    after="Not yet recorded — no weekly-report switchover has happened yet",
)


def get_build_log() -> BuildLog:
    return BuildLog(
        milestones=list(MILESTONES),
        weekly_report_switchover=WEEKLY_REPORT_SWITCHOVER,
    )
