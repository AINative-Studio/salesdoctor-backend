"""SD-60: in-process store of each company's alert rules and their vote
tallies, keyed by company_id then rule_id -- same deliberate in-process
scope as this repo's other stores (app/stores/alerts.py (SD-39),
app/stores/alert_votes.py (SD-38)) ahead of SD-04's real dedicated-
Postgres RLS table.

Decision made by Toby (not Paul), flagged for override if wrong:
A rule qualifies for quieting once it has received at least
QUIET_MIN_TOTAL_VOTES total votes AND at least QUIET_NOISE_RATIO_THRESHOLD
of those votes are "Noise" (not Useful). Below the minimum sample size, a
rule is never quieted regardless of ratio -- too little signal to act on.
This was an explicit open blocker on the SD-60 issue ("NEEDS FROM
PAUL/USER: a defined 'mostly Noise' vote-ratio threshold -- a product
decision, not a code gap") that the project owner has now resolved
directly, so this module encodes that exact decision rather than
inventing one (DoD: "No AI arithmetic").

Quieting mechanism: doubling the rule's cooldown_minutes. This repo has
no existing alert-firing engine to hook a "stronger trigger threshold"
into (SD-36, the only story that would define per-rule trigger content,
is separately blocked on Paul's actual four rules -- confirmed by grep:
no AlertRule model existed anywhere before this story). Cooldown is the
one mechanism already present in this domain's own vocabulary (SD-36's
AC: "Each has a cooldown. No duplicate alert opens while a rule is
cooling down.") and demonstrably makes a rule fire less without needing
that still-missing trigger content -- so doubling cooldown_minutes is
the mechanism used here, in line with the SD-60 issue's own text ("e.g.
by doubling its cooldown period").

No AlertRule model/store existed anywhere in this repo before this
story (confirmed by grep across app/) -- SD-36 (Paul's four launch alert
rules) is separately blocked on the content of those four rules, but the
quieting mechanism itself does not need to know what any specific rule
watches, only its cooldown and vote tally. This module ships that
mechanism against a minimal company-scoped AlertRule; SD-36 populates it
with real rule content later, same "ship the mechanism ahead of the
content story" precedent as app/stores/moves.py (SD-33) landing ahead of
SD-36 itself.
"""
import uuid
from typing import Dict, Literal, Optional, TypedDict

RuleVote = Literal["useful", "noise"]

#: A rule needs at least this many total votes before quieting can ever
#: apply -- too little signal below this, regardless of ratio (Toby's
#: decision).
QUIET_MIN_TOTAL_VOTES = 5

#: A rule quiets once at least this fraction of its (>= QUIET_MIN_TOTAL_
#: VOTES) total votes are "noise" (Toby's decision).
QUIET_NOISE_RATIO_THRESHOLD = 0.7

#: Starting cooldown for a newly created rule, in minutes, before any
#: quieting has ever applied to it. SD-36 (Paul's four launch alert
#: rules) is still blocked on the real per-rule cooldown values -- this
#: is only a placeholder default this story's quieting math doubles from,
#: not a business rule imposed on every real rule SD-36 eventually adds.
DEFAULT_COOLDOWN_MINUTES = 60


class QuietReason(TypedDict):
    """Why a rule was quieted, and what changed -- kept on the rule itself
    so the change and its reason stay visible (AC 2), and so SD-61 ("See
    why a rule was quieted") has a real field to read instead of
    re-deriving it."""

    total_votes: int
    noise_votes: int
    noise_ratio: float
    min_total_votes_required: int
    noise_ratio_threshold: float
    previous_cooldown_minutes: int
    new_cooldown_minutes: int


class AlertRule(TypedDict):
    id: str
    company_id: str
    name: str
    cooldown_minutes: int
    useful_votes: int
    noise_votes: int
    quieted: bool
    quiet_reason: Optional[QuietReason]


# company_id -> rule_id -> AlertRule
alert_rules_store: Dict[str, Dict[str, AlertRule]] = {}


def create_rule(company_id: str, name: str) -> AlertRule:
    """Create a new rule for this company, starting unquieted at
    DEFAULT_COOLDOWN_MINUTES. Scoped strictly to this company_id --
    stored only under this company's own bucket (row-level security)."""
    rule: AlertRule = {
        "id": str(uuid.uuid4()),
        "company_id": company_id,
        "name": name,
        "cooldown_minutes": DEFAULT_COOLDOWN_MINUTES,
        "useful_votes": 0,
        "noise_votes": 0,
        "quieted": False,
        "quiet_reason": None,
    }
    alert_rules_store.setdefault(company_id, {})[rule["id"]] = rule
    return rule


def rules_for_company(company_id: str) -> list[AlertRule]:
    """Every rule that belongs to this company. Scoped strictly by
    company_id -- never reachable via another company's id."""
    return list(alert_rules_store.get(company_id, {}).values())


def get_rule(company_id: str, rule_id: str) -> Optional[AlertRule]:
    """One company's rule by id, or None if it doesn't exist for that
    company. Scoped strictly by company_id -- a rule_id that belongs to a
    different company is never returned (row-level security)."""
    return alert_rules_store.get(company_id, {}).get(rule_id)


def record_rule_vote(company_id: str, rule_id: str, vote: RuleVote) -> Optional[AlertRule]:
    """Tally one more vote against this rule and re-check whether it now
    qualifies for quieting (AC: "A rule with mostly Noise votes fires
    less for that company"). A strict no-op -- including never touching
    another company's rule of the same rule_id -- when rule_id does not
    belong to company_id (row-level security).

    Quieting only ever tightens going forward: once quieted, a later
    vote that pulls the running ratio back under threshold does not
    un-quiet it -- there is no un-quiet mechanism in this story's AC.
    """
    rule = get_rule(company_id, rule_id)
    if rule is None:
        return None

    if vote == "noise":
        rule["noise_votes"] += 1
    else:
        rule["useful_votes"] += 1

    if rule["quieted"]:
        return rule

    total_votes = rule["useful_votes"] + rule["noise_votes"]
    if total_votes < QUIET_MIN_TOTAL_VOTES:
        return rule

    noise_ratio = rule["noise_votes"] / total_votes
    if noise_ratio < QUIET_NOISE_RATIO_THRESHOLD:
        return rule

    previous_cooldown = rule["cooldown_minutes"]
    new_cooldown = previous_cooldown * 2
    rule["quieted"] = True
    rule["cooldown_minutes"] = new_cooldown
    rule["quiet_reason"] = {
        "total_votes": total_votes,
        "noise_votes": rule["noise_votes"],
        "noise_ratio": noise_ratio,
        "min_total_votes_required": QUIET_MIN_TOTAL_VOTES,
        "noise_ratio_threshold": QUIET_NOISE_RATIO_THRESHOLD,
        "previous_cooldown_minutes": previous_cooldown,
        "new_cooldown_minutes": new_cooldown,
    }
    return rule
