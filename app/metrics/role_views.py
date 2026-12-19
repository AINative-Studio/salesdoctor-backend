"""SD-21: As a user, I want role views, so that I see what matters for
my job.

This module is a pure category filter over SD-19's already-computed
six-KPI scorecard payload (app/metrics/headline_kpis.py,
app/routers/kpis.py) -- it never recalculates, re-derives, or touches
any KPI's value. "Switching views changes which KPIs are shown, never
any number's value" (this story's own AC) is enforced structurally by
construction: filtering a list by a fixed key never mutates an element.

Adapts smb-dash/src/lib/kpi/metricUtils.ts's getMetricsByCategory /
getExecutiveMetrics pattern (the issue's "Code to reuse" note) -- that
file is presentation-only category-filter logic over a metrics list,
which is exactly this module's job here, ported from TypeScript to
Python with no change in shape: a fixed role -> category(ies) mapping,
and a filter function that keeps only the KPIs whose category matches
the requested role.

The four roles (AC: "Executive, Sales, Marketing and Implementation
and CS") are mapped onto SD-19's fixed six HEADLINE_KPIS
(app/metrics/headline_kpis.HEADLINE_KPIS) by what each role's job
actually needs visibility into, given only the KPIs SD-19 computes
today:

- executive: the whole-company health picture -- recurring revenue,
  realized revenue, how many customers, and retention. (mrr,
  new_revenue, active_customers, grr)
- sales: what Sales is actively working and converting --
  open_pipeline_value and new_leads (top-of-funnel and pipeline), plus
  active_customers (closed-won count Sales cares about directly).
- marketing: top-of-funnel generation and what it is feeding into --
  new_leads and open_pipeline_value.
- implementation_and_cs: post-sale health -- active_customers (the
  base CS/Implementation owns) and grr (whether that base is retained).

No role sees mrr or new_revenue except executive: raw revenue totals
are an executive-level number in this repo's only two connectors
(HubSpot, Stripe) -- CS/Implementation and Marketing act on retention
and lead/pipeline counts, not on company-wide dollar totals, and Sales
already gets its own pipeline-dollar number (open_pipeline_value)
without also needing the aggregate company number. This mapping is a
defensible default, flagged here for override the same way SD-19's own
HEADLINE_KPIS list flagged its default six-KPI set -- nothing about
this module's filter mechanism depends on exactly which KPI lands in
which role.
"""
from __future__ import annotations

from enum import Enum
from typing import Dict, Tuple


class RoleView(str, Enum):
    """The four role views this story's AC names. str-subclassed so
    FastAPI's query-param validation rejects any other value with a 422
    automatically, the same way an invalid enum value always does."""

    EXECUTIVE = "executive"
    SALES = "sales"
    MARKETING = "marketing"
    IMPLEMENTATION_AND_CS = "implementation_and_cs"


#: role -> the ordered set of HEADLINE_KPIS kpi keys that role's view
#: shows. Every key here must be one of app.metrics.headline_kpis's
#: HEADLINE_KPIS -- this module filters that existing set, it never
#: introduces a KPI of its own.
ROLE_KPI_CATEGORIES: Dict[RoleView, Tuple[str, ...]] = {
    RoleView.EXECUTIVE: ("mrr", "new_revenue", "active_customers", "grr"),
    RoleView.SALES: ("open_pipeline_value", "new_leads", "active_customers"),
    RoleView.MARKETING: ("new_leads", "open_pipeline_value"),
    RoleView.IMPLEMENTATION_AND_CS: ("active_customers", "grr"),
}


def get_metrics_by_category(kpis: list, role: RoleView) -> list:
    """Port of smb-dash's getMetricsByCategory: keep only the items in
    `kpis` whose `kpi` key is in the requested role's category set, in
    the same relative order they arrived in. Pure filter -- every
    returned item is the exact same object/values that came in, never a
    copy with any field recomputed."""
    allowed = ROLE_KPI_CATEGORIES[role]
    return [kpi for kpi in kpis if kpi["kpi"] in allowed]


def get_executive_metrics(kpis: list) -> list:
    """Port of smb-dash's getExecutiveMetrics: the executive role's
    metrics specifically, as its own named entry point (mirroring the
    source file having a dedicated function for this one role alongside
    the general category filter)."""
    return get_metrics_by_category(kpis, RoleView.EXECUTIVE)
