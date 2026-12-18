"""SD-14: As a company, I want HubSpot data cleaned by my rules, so that
test and internal rows don't skew the numbers.

This module is the rule engine only — it knows nothing about HTTP, storage,
or any particular connector. It takes a list of plain row dicts plus a
`CleaningRules` config and returns the surviving rows (with stage IDs
normalized) plus a per-rule removal count.

Scope, per the gap analysis (docs/gap-analysis.md, SD-14 row and the
Proposed splits section): "Build new ... None found." Three behaviors are
bundled here deliberately for this story's size (strip, normalize, count);
the gap analysis itself flags that if stage-ID mapping ever needs a heavy
dedicated config surface, splitting into a generic strip/count engine
(this module) and a HubSpot-specific stage map is the natural follow-up —
not needed yet, since the mapping here is a plain dict.

By design (DoD: "No AI arithmetic") this module does no scoring,
classification, or numeric transformation of row *values* — it only
matches rows against plain string rules and counts them.
"""
from __future__ import annotations

from typing import Dict, List

from pydantic import BaseModel, Field

#: The standard stage set every company's funnel is normalized onto.
#: Deliberately small and generic rather than HubSpot's full raw pipeline
#: vocabulary — a company's own stage_map decides which raw HubSpot stage
#: IDs land on which of these.
STANDARD_STAGES = [
    "new",
    "qualified",
    "meeting_scheduled",
    "proposal_sent",
    "negotiation",
    "won",
    "lost",
]

#: Default raw HubSpot deal-stage IDs mapped onto the standard set above.
#: A company can override/extend this via PUT /companies/{id}/cleaning-rules.
DEFAULT_STAGE_MAP: Dict[str, str] = {
    "appointmentscheduled": "meeting_scheduled",
    "qualifiedtobuy": "qualified",
    "presentationscheduled": "proposal_sent",
    "decisionmakerboughtin": "negotiation",
    "contractsent": "negotiation",
    "closedwon": "won",
    "closedlost": "lost",
}

#: Substrings matched (case-insensitively) against a row's email/domain to
#: catch test rows, e.g. "qa+test@...", "test-account@...".
TEST_ROW_MARKERS = ["test", "qa+", "+test"]

#: Substrings matched against email/domain/company_name to catch sandbox
#: environments (HubSpot's own sandbox portals, demo data, etc).
SANDBOX_ROW_MARKERS = ["sandbox", "demo"]


class StripRule(BaseModel):
    """One strip rule: an id the UI/API refers to it by, and whether it is
    currently enabled for a company."""

    id: str
    enabled: bool = True


class CleaningRules(BaseModel):
    """A company's full cleaning-rule configuration.

    `strip_rules` controls which strip rules are active; `stage_map` is the
    raw-stage-id -> standard-stage-id lookup used for normalization. Any
    raw stage id with no entry here is left untouched (normalization only
    ever rewrites known ids — it never blanks or drops an unknown one).
    """

    strip_rules: List[StripRule] = Field(default_factory=list)
    stage_map: Dict[str, str] = Field(default_factory=dict)


def _default_strip_rules() -> List[StripRule]:
    return [
        StripRule(id="strip_test_rows", enabled=True),
        StripRule(id="strip_sandbox_rows", enabled=True),
        StripRule(id="strip_internal_rows", enabled=True),
    ]


def default_cleaning_rules() -> CleaningRules:
    """A fresh, sensible default config for a company that hasn't
    customized its cleaning rules yet."""
    return CleaningRules(
        strip_rules=_default_strip_rules(),
        stage_map=dict(DEFAULT_STAGE_MAP),
    )


#: Module-level default, used by callers that just need the generic
#: strip/normalize behavior without a company-specific override.
DEFAULT_CLEANING_RULES = default_cleaning_rules()


class RuleCount(BaseModel):
    """How many rows one strip rule removed."""

    rule_id: str
    rows_removed: int


class CleaningResult(BaseModel):
    """The output of applying a CleaningRules config to a batch of rows:
    the surviving rows (stage-normalized) plus a per-rule removal count."""

    rows: List[dict]
    rule_counts: List[RuleCount]


def _row_text(row: dict) -> str:
    """A single lowercase blob of the fields strip rules match against, so
    adding a field to check means editing this function, not every rule."""
    parts = [
        str(row.get("email", "")),
        str(row.get("company_name", "")),
        str(row.get("domain", "")),
    ]
    return " ".join(parts).lower()


def _matches_any(text: str, markers: List[str]) -> bool:
    return any(marker in text for marker in markers)


def _is_test_row(row: dict) -> bool:
    return _matches_any(_row_text(row), TEST_ROW_MARKERS)


def _is_sandbox_row(row: dict) -> bool:
    return _matches_any(_row_text(row), SANDBOX_ROW_MARKERS)


def _is_internal_row(row: dict, internal_domain: str = "ourcompany.com") -> bool:
    email = str(row.get("email", "")).lower()
    return email.endswith(f"@{internal_domain}")


#: Strip rule id -> the predicate that decides if a row matches it.
#: Adding a new strip rule means adding one entry here and to
#: `_default_strip_rules()` — the apply loop below needs no changes.
STRIP_PREDICATES = {
    "strip_test_rows": _is_test_row,
    "strip_sandbox_rows": _is_sandbox_row,
    "strip_internal_rows": _is_internal_row,
}


def apply_cleaning_rules(rows: List[dict], rules: CleaningRules) -> CleaningResult:
    """Apply one company's cleaning rules to a batch of rows.

    Strip rules run in a fixed order (test, sandbox, internal) so a row
    matching more than one rule is attributed to the first rule it hits,
    never double-counted across rules. Surviving rows then have their
    `stage` field normalized via `rules.stage_map` — a raw stage id with no
    mapping entry is left exactly as-is.
    """
    enabled_rule_ids = {rule.id for rule in rules.strip_rules if rule.enabled}

    rule_counts: Dict[str, int] = {rule.id: 0 for rule in rules.strip_rules}
    surviving: List[dict] = []

    for row in rows:
        removed_by = None
        for rule_id, predicate in STRIP_PREDICATES.items():
            if rule_id in enabled_rule_ids and predicate(row):
                removed_by = rule_id
                break

        if removed_by is not None:
            rule_counts[removed_by] = rule_counts.get(removed_by, 0) + 1
            continue

        cleaned_row = dict(row)
        raw_stage = cleaned_row.get("stage")
        if raw_stage is not None and raw_stage in rules.stage_map:
            cleaned_row["stage"] = rules.stage_map[raw_stage]
        surviving.append(cleaned_row)

    return CleaningResult(
        rows=surviving,
        rule_counts=[RuleCount(rule_id=rid, rows_removed=count) for rid, count in rule_counts.items()],
    )
