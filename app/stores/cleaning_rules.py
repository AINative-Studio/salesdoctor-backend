"""In-process cleaning-rules store, keyed by company_id.

SD-14 scope only: give each company its own cleaning-rule configuration,
so one company's saved rules (and the counts produced from applying them)
can never be read back through another company's id — same deliberate
in-memory scope as app/stores/companies.py (SD-02) and
app/stores/sync_runs.py (SD-12), ahead of SD-04's real dedicated-Postgres
RLS table. Swapping this dict for the real table is SD-04's job, not
SD-14's.
"""
from typing import Dict

from app.cleaning.rules import CleaningRules, default_cleaning_rules

cleaning_rules_store: Dict[str, CleaningRules] = {}


def get_cleaning_rules(company_id: str) -> CleaningRules:
    """This company's saved cleaning rules, or sensible defaults if it
    hasn't customized them yet. Never falls back to another company's
    config."""
    return cleaning_rules_store.get(company_id, default_cleaning_rules())


def set_cleaning_rules(company_id: str, rules: CleaningRules) -> CleaningRules:
    cleaning_rules_store[company_id] = rules
    return rules
