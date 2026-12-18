"""In-process enterprise-outlier-threshold store, keyed by company_id.

SD-32 scope only: give each company its own outlier-size threshold, so
one company's saved threshold can never be read back, nor overwritten,
through another company's id — same deliberate in-memory scope as
app/stores/cleaning_rules.py (SD-14) and app/stores/companies.py (SD-02),
ahead of SD-04's real dedicated-Postgres RLS table. Swapping this dict
for the real table is SD-04's job, not SD-32's.
"""
from typing import Dict

#: Deals at or above this amount are "enterprise outliers" for a company
#: that hasn't set its own threshold yet. The PRD and issue leave the
#: exact figure to each company ("a set size" — no fixed number is given
#: in the AC), so this is only a starting default a company can override
#: via PUT, never a business rule imposed on every company.
DEFAULT_THRESHOLD = 100_000.0

enterprise_outlier_rules_store: Dict[str, float] = {}


def get_threshold(company_id: str) -> float:
    """This company's saved outlier threshold, or the default if it
    hasn't set one yet. Never falls back to another company's threshold.
    """
    return enterprise_outlier_rules_store.get(company_id, DEFAULT_THRESHOLD)


def set_threshold(company_id: str, threshold: float) -> float:
    enterprise_outlier_rules_store[company_id] = threshold
    return threshold
