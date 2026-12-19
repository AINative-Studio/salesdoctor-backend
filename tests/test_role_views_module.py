"""SD-21: unit tests for app/metrics/role_views.py's pure filter
functions, independent of the HTTP layer.

Covers the module's second named entry point,
get_executive_metrics -- the direct port of smb-dash's
getExecutiveMetrics -- which the router does not call on its own (it
uses the general get_metrics_by_category for every role, executive
included), so it needs its own direct test for full coverage.
"""
from app.metrics.role_views import (
    ROLE_KPI_CATEGORIES,
    RoleView,
    get_executive_metrics,
    get_metrics_by_category,
)

_ALL_SIX = [
    {"kpi": "mrr", "value": 1.0},
    {"kpi": "new_revenue", "value": 2.0},
    {"kpi": "active_customers", "value": 3.0},
    {"kpi": "open_pipeline_value", "value": 4.0},
    {"kpi": "new_leads", "value": 5.0},
    {"kpi": "grr", "value": 6.0},
]


def test_get_executive_metrics_matches_the_executive_category_mapping():
    result = get_executive_metrics(_ALL_SIX)

    assert {kpi["kpi"] for kpi in result} == set(ROLE_KPI_CATEGORIES[RoleView.EXECUTIVE])


def test_get_executive_metrics_returns_the_same_items_get_metrics_by_category_would():
    assert get_executive_metrics(_ALL_SIX) == get_metrics_by_category(_ALL_SIX, RoleView.EXECUTIVE)


def test_get_metrics_by_category_preserves_input_order():
    result = get_metrics_by_category(_ALL_SIX, RoleView.SALES)

    assert [kpi["kpi"] for kpi in result] == ["active_customers", "open_pipeline_value", "new_leads"]


def test_get_metrics_by_category_never_mutates_a_returned_item():
    result = get_metrics_by_category(_ALL_SIX, RoleView.MARKETING)

    for kpi in result:
        original = next(k for k in _ALL_SIX if k["kpi"] == kpi["kpi"])
        assert kpi is original


def test_every_role_maps_only_to_kpis_in_the_fixed_six():
    from app.metrics.headline_kpis import HEADLINE_KPIS

    for category in ROLE_KPI_CATEGORIES.values():
        for kpi_key in category:
            assert kpi_key in HEADLINE_KPIS
