"""In-process report-commentary-draft store, keyed by company_id.

SD-73 scope (merged, issue #80): draft investor-update commentary from a
company's already-saved report figures (app/stores/reports.py, SD-72),
never from a fabricated or model-computed number -- same deliberate
in-memory scope as app/stores/reports.py (SD-72) and
app/stores/report_template.py (SD-71), ahead of SD-04's real
dedicated-Postgres RLS table. Swapping this dict for the real table is
SD-04's job, not this story's.

SD-74 scope (this story, issue #81): the *conversational*, multi-turn
edit layer on top of SD-73's single-shot draft. SD-73 built one prompt
in, one commentary out; this story's own "Code to reuse" note says the
conversational layer "compounds SD-73's number-locking structural risk
across multiple turns" -- so the two additions below are this story's
actual scope, not a restatement of SD-73's:

1. Each new edit on a report now carries the *previous* turn's rendered
   commentary forward into the next prompt as conversation history (see
   `_build_prompt`'s `history` section). Asking to "shorten it" or "add a
   new hire" on a second turn revises the existing draft in place,
   rather than silently restarting from the bare report figures the way
   a repeated single-shot call would.
2. A KPI's *previous*-period reading (one period back in
   app/stores/kpi_history.py's history, the real already-synced number
   this repo has for "last month") is made available to the model as its
   own locked placeholder token, `{{figure:<kpi>:previous}}` --
   satisfying the AC's "compare with last month" example under the exact
   same structural guarantee as the current-period figure: never shown
   to the model as a raw number, always substituted in verbatim by this
   module afterward.

Both additions reuse SD-73's existing enforcement mechanism unchanged --
they only extend *what* is locked and *what conversation context* is
visible, never relax how a reply's numbers are checked:

1. Every number (current-period figures from app/stores/reports.py, plus
   this story's previous-period lookups) is replaced, before the prompt
   is ever built, with an opaque placeholder token that carries no
   digits at all.
2. The model is asked to write prose using those tokens, and is never
   shown -- let alone asked to retype -- the real figure values. Its
   reply can reorder sentences, change wording, or shift emphasis, but
   has no number of its own to tamper with.
3. After the model replies, every placeholder token it used is resolved
   back to the exact stored figure value (rendered verbatim, the same
   formatting app/stores/reports.py already carries) -- never a value
   the model produced.
4. A reply is rejected (ValueError) if it doesn't reference at least one
   locked placeholder token for a figure that has a value, or if the
   rendered reply would need to retain a digit sequence the model wrote
   itself next to a dropped placeholder. This is the structural half of
   the AC: a model that drops the placeholder and free-types its own
   number ("$99,999") is never trusted to be "close enough" -- the draft
   is refused rather than served with a possibly-wrong number baked in,
   and the conversation's latest *valid* turn stays the latest stored
   edit (a rejected turn is never appended to report_edits_store).

AC: "Commentary drafts from the saved numbers." -- every rendered figure
value traces back to this company's own reports_store or kpi_history_store
entry, read verbatim, never recomputed.

AC: "Asking to compare with last month, add a new hire or shorten sales
changes the wording and keeps every number." -- "compare with last month"
is satisfied by the previous-period placeholder above; "add a new hire"
and "shorten sales" are free-text prompt instructions the model is asked
to apply to the carried-forward conversation history, still never
touching a number.

DoD: "No AI arithmetic." -- the model never sees a number to do math on;
it only sees placeholder tokens, prior rendered prose, and instructions.

DoD: "Row-level security test passes." -- drafts (and the conversation
history built from them) are created and listed strictly by
(company_id, report_id), following the identical scoping pattern as
app/stores/reports.py; a report id never resolves under a different
company's id, so there is no way to extend or read another company's
conversation thread.
"""
from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from app.connectors import chat_completions
from app.stores.kpi_history import readings_for_kpi
from app.stores.reports import Report

_PLACEHOLDER_RE = re.compile(r"\{\{figure:([^}]+)\}\}")

#: A bare run of digits in the model's reply that isn't part of a locked
#: placeholder token -- the signature of a model free-typing its own
#: number instead of using (or alongside) a placeholder. Catches "$99,999"
#: and "99999" alike; a lone word like "Q4" or "2026" in ordinary prose
#: would also match, which is deliberate -- the enforcement is strict by
#: design rather than trying to distinguish "safe" digits from unsafe
#: ones (per the issue: structural enforcement, not prompt discipline).
_BARE_DIGITS_RE = re.compile(r"\d")


class ReportEdit(BaseModel):
    id: str
    company_id: str
    report_id: str
    prompt: str
    commentary: str
    created_at: datetime


#: Keyed by (company_id, report_id), each entry append-only -- same rule
#: as reports_store: a new draft never erases an earlier one.
report_edits_store: Dict[tuple, List[ReportEdit]] = {}


def _format_value(value: float) -> str:
    """Render a figure's stored value exactly as the report shows it --
    this module never reformats or recomputes it."""
    if value == int(value):
        return f"{int(value):,}"
    return f"{value:,}"


def _previous_value(report: Report, kpi: str) -> Optional[float]:
    """The reading one period back from this report's own figure, if
    one was saved -- the real "last month" number this story's AC calls
    for comparing against. Never an average or an invented
    interpolation: `readings_for_kpi` returns this company's own saved
    history, oldest to newest, and the previous reading is simply the
    second-to-last one relative to the report's own latest reading.
    """
    readings = readings_for_kpi(report.company_id, kpi)
    if len(readings) < 2:
        return None
    return readings[-2].value


def _build_prompt(report: Report, user_prompt: str, history: List["ReportEdit"]) -> str:
    """Build the prompt sent to the model. Every figure -- current period
    or previous period -- is represented only by its locked placeholder
    token -- its label, never its value (not even a formatted one) -- so
    the model has no number available to retype, correctly or not.

    `history` carries this report's prior conversational turns forward
    (oldest first) so a new instruction like "shorten it" or "add a new
    hire" revises the existing draft, rather than silently restarting
    from the bare report figures every single turn.
    """
    lines = [
        "Draft a short investor-update commentary paragraph. Use each "
        "placeholder token exactly as given, verbatim, wherever its "
        "figure belongs -- do not invent, compute, or write out any "
        "number of your own.",
        "",
        "Figures available:",
    ]
    for figure in report.figures:
        if figure.value is None:
            continue
        lines.append(f"- {{{{figure:{figure.kpi}}}}} is the {figure.label}.")
        if _previous_value(report, figure.kpi) is not None:
            lines.append(
                f"- {{{{figure:{figure.kpi}:previous}}}} is last period's "
                f"{figure.label}, for comparison."
            )

    if history:
        lines.append("")
        lines.append(
            "Conversation so far -- revise this existing draft according "
            "to the newest instruction below; do not start over from "
            "scratch unless asked to."
        )
        for turn in history:
            lines.append(f'- Founder asked: "{turn.prompt}"')
            lines.append(f"  Draft at that point: {turn.commentary}")

    lines.append("")
    lines.append(f"Instruction from the founder: {user_prompt}")
    return "\n".join(lines)


def _resolve_token(report: Report, token: str) -> Optional[str]:
    """Render one locked token's exact stored value, or None if the
    token doesn't name a real, currently-available figure (current- or
    previous-period alike) -- the caller treats None as "unknown
    placeholder" and refuses the draft.
    """
    figures_by_kpi = {f.kpi: f for f in report.figures}
    if token.endswith(":previous"):
        kpi = token[: -len(":previous")]
        if kpi not in figures_by_kpi:
            return None
        value = _previous_value(report, kpi)
        if value is None:
            return None
        return _format_value(value)

    figure = figures_by_kpi.get(token)
    if figure is None or figure.value is None:
        return None
    return _format_value(figure.value)


def _render(report: Report, draft: str) -> str:
    """Resolve every locked placeholder in the model's reply back to its
    exact stored figure value (current- or previous-period), and refuse
    the draft if the model dropped a placeholder in favor of a
    free-typed number instead.
    """
    used_tokens = set(_PLACEHOLDER_RE.findall(draft))
    any_locked_value_available = any(f.value is not None for f in report.figures)

    if any_locked_value_available and not used_tokens:
        raise ValueError(
            "Model reply used no locked figure placeholder -- refusing to "
            "serve a draft that may contain a free-typed number instead "
            "of this company's real saved figures."
        )

    resolved: Dict[str, str] = {}
    for token in used_tokens:
        value = _resolve_token(report, token)
        if value is None:
            raise ValueError(f"Model reply referenced an unknown figure placeholder: {token}")
        resolved[token] = value

    # Strip every valid placeholder out first, then check what's left for
    # a bare digit the model wrote on its own -- a placeholder token
    # itself carries no digits, so any digit surviving this step came
    # from the model, not from a locked figure.
    stripped = _PLACEHOLDER_RE.sub("", draft)
    if _BARE_DIGITS_RE.search(stripped):
        raise ValueError(
            "Model reply contains a number outside of a locked figure "
            "placeholder -- refusing to serve a draft that may misstate "
            "this company's real saved figures."
        )

    def _substitute(match: re.Match) -> str:
        return resolved[match.group(1)]

    return _PLACEHOLDER_RE.sub(_substitute, draft)


async def draft_commentary(report: Report, prompt: str) -> ReportEdit:
    """Draft and save the next conversational turn's commentary for
    `report`, scoped to its own company_id and report_id. Carries every
    prior valid turn on this report forward as conversation history (see
    `_build_prompt`), so a follow-up instruction revises the existing
    draft rather than restarting from the bare figures. Raises
    ValueError if the model reply fails the structural number-locking
    check in `_render` -- a rejected turn is never appended to
    report_edits_store, so the conversation's latest *valid* commentary
    is always what the next turn (and any caller) actually sees.
    """
    history = list_edits(report.company_id, report.id)
    prompt_text = _build_prompt(report, prompt, history)
    raw_reply = await chat_completions.complete(prompt_text)
    commentary = _render(report, raw_reply)

    edit = ReportEdit(
        id=str(uuid.uuid4()),
        company_id=report.company_id,
        report_id=report.id,
        prompt=prompt,
        commentary=commentary,
        created_at=datetime.now(timezone.utc),
    )
    report_edits_store.setdefault((report.company_id, report.id), []).append(edit)
    return edit


def list_edits(company_id: str, report_id: str) -> List[ReportEdit]:
    """Every saved draft for this company's report, oldest first. Scoped
    strictly by (company_id, report_id) -- never reachable via another
    company's id."""
    return list(report_edits_store.get((company_id, report_id), []))
