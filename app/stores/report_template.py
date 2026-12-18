"""In-process report-template store, keyed by company_id.

SD-71 scope only: give each company its own report-template configuration
(standard sections, each with a title/order/enabled flag), so one
company's saved template can never be read back through another
company's id — same deliberate in-memory scope as
app/stores/cleaning_rules.py (SD-14) and app/stores/companies.py (SD-02),
ahead of SD-04's real dedicated-Postgres RLS table. Swapping this dict
for the real table is SD-04's job, not SD-71's.
"""
from __future__ import annotations

from typing import Dict, List

from pydantic import BaseModel, Field

#: The standard investor-update sections every monthly report ships with,
#: in their default display order. A company can rename, reorder, add, or
#: disable sections via PUT /companies/{id}/report-template — this list is
#: only the starting point for a company that hasn't customized it yet.
DEFAULT_SECTIONS: List[Dict] = [
    {"id": "headline_kpis", "title": "Headline KPIs", "order": 1, "enabled": True},
    {"id": "highlights", "title": "Highlights", "order": 2, "enabled": True},
    {"id": "lowlights", "title": "Lowlights", "order": 3, "enabled": True},
    {"id": "asks", "title": "Asks", "order": 4, "enabled": True},
]


class ReportSection(BaseModel):
    id: str
    title: str
    order: int
    enabled: bool = True


class ReportTemplate(BaseModel):
    sections: List[ReportSection] = Field(default_factory=list)


def default_report_template() -> ReportTemplate:
    """A fresh copy of the standard sections — never a shared mutable
    instance, so one company's later edits can't leak into another
    company's "unconfigured" default view."""
    return ReportTemplate(sections=[ReportSection(**s) for s in DEFAULT_SECTIONS])


report_template_store: Dict[str, ReportTemplate] = {}


def get_report_template(company_id: str) -> ReportTemplate:
    """This company's saved report template, or the standard sections if
    it hasn't customized them yet. Never falls back to another company's
    config."""
    return report_template_store.get(company_id, default_report_template())


def set_report_template(company_id: str, template: ReportTemplate) -> ReportTemplate:
    report_template_store[company_id] = template
    return template
