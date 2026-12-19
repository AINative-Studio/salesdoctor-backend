"""SD-70: As a founder, I want cash and runway figures, so that the
report is complete.

Acceptance criteria under test:
- Cash, burn, runway and revenue growth come from the platform Ledger
  service (core's GET /api/v1/ledger/kpis/summary and
  GET /api/v1/ledger/kpis/trends — see app/connectors/ledger_kpis.py's
  module docstring for why these, read directly from core, are the real
  endpoints named on the issue's "Code to reuse" note).

Definition of done also covered here:
- Starts with a failing test (this file).
- Read-only connectors: every Ledger call made is a GET; nothing here
  writes back to Ledger.
- No AI arithmetic: every figure recorded is the verbatim metric_value
  Ledger returned — no model call touches a number.
- Row-level security test passes: one company's ledger-synced readings
  must never be reachable, nor overwritten, through another company's id.
"""
import asyncio

import httpx
import pytest
from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.config import settings
from app.connectors import ledger_kpis as ledger_kpis_module
from app.connectors.ledger_kpis import LedgerKpisError
from app.main import app
from app.stores.companies import companies_store
from app.stores.kpi_history import kpi_history_store

client = TestClient(app)

VERIFIED_USER = {
    "status": "READY",
    "email": "owner@example.com",
    "user_id": "11111111-1111-1111-1111-111111111111",
    "project_id": "proj-1",
    "organization_id": "org-1",
    "auth_method": "api_key",
    "tier": "pro",
    "role": "user",
}

SUMMARY_RESPONSE = {
    "metrics": [
        {
            "metric_name": "cash_on_hand",
            "metric_value": 250_000.0,
            "metric_unit": "usd",
            "period_id": "2026-12",
            "delta_percent": -4.2,
            "delta_absolute": -11_000.0,
            "comparison_type": "month_over_month",
        },
        {
            "metric_name": "burn_rate",
            "metric_value": 45_000.0,
            "metric_unit": "usd",
            "period_id": "2026-12",
            "delta_percent": 2.1,
            "delta_absolute": 925.0,
            "comparison_type": "month_over_month",
        },
        {
            "metric_name": "runway_months",
            "metric_value": 5.5,
            "metric_unit": "months",
            "period_id": "2026-12",
            "delta_percent": None,
            "delta_absolute": None,
            "comparison_type": None,
        },
        {
            "metric_name": "total_revenue",
            "metric_value": 80_000.0,
            "metric_unit": "usd",
            "period_id": "2026-12",
            "delta_percent": 12.5,
            "delta_absolute": 8_900.0,
            "comparison_type": "month_over_month",
        },
    ],
    "period_id": "2026-12",
    "organization_id": "org-acme",
}


def _override_verified_user():
    return VERIFIED_USER


def setup_function():
    companies_store.clear()
    kpi_history_store.clear()
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    kpi_history_store.clear()


def _create_company(name: str = "Acme Inc") -> str:
    resp = client.post("/companies", json={"name": name})
    assert resp.status_code == 201
    return resp.json()["id"]


def _mock_ledger_summary(respx_mock, payload: dict = SUMMARY_RESPONSE):
    respx_mock.get("https://api.ainative.studio/api/v1/ledger/kpis/summary").mock(
        return_value=httpx.Response(200, json=payload)
    )


def test_sync_records_cash_burn_runway_and_revenue_from_the_ledger_summary(respx_mock):
    """AC: cash, burn, runway and revenue growth come from the platform
    Ledger service. 'Revenue growth' here is total_revenue's recorded
    reading plus Ledger's own precomputed delta -- no arithmetic is
    performed in this service."""
    _mock_ledger_summary(respx_mock)
    company_id = _create_company()

    resp = client.post(f"/companies/{company_id}/kpis/ledger-sync")

    assert resp.status_code == 200
    body = resp.json()
    values = {f["kpi"]: f["value"] for f in body["figures"]}
    assert values == {
        "cash_on_hand": 250_000.0,
        "burn_rate": 45_000.0,
        "runway_months": 5.5,
        "total_revenue": 80_000.0,
    }
    growth = {f["kpi"]: f["delta_percent"] for f in body["figures"]}
    assert growth["total_revenue"] == 12.5


def test_sync_is_read_only_and_never_posts_to_the_ledger_service(respx_mock):
    """DoD: 'Read-only connectors' -- the sync must only ever call Ledger
    with GET, never write back to it."""
    _mock_ledger_summary(respx_mock)
    company_id = _create_company()

    client.post(f"/companies/{company_id}/kpis/ledger-sync")

    for call in respx_mock.calls:
        assert call.request.method == "GET"


def test_sync_stores_each_metric_as_a_kpi_history_reading(respx_mock):
    """Recorded readings must land in the same kpi_history_store SD-22's
    trend endpoint and SD-72's reports already read from -- this is how
    the report becomes 'complete' per the AC."""
    _mock_ledger_summary(respx_mock)
    company_id = _create_company()

    client.post(f"/companies/{company_id}/kpis/ledger-sync")

    trend_resp = client.get(f"/companies/{company_id}/kpis/cash_on_hand/trend")
    assert trend_resp.status_code == 200
    readings = trend_resp.json()["readings"]
    assert len(readings) == 1
    assert readings[0]["value"] == 250_000.0


def test_sync_skips_a_metric_with_no_numeric_value_rather_than_recording_a_fabricated_zero(
    respx_mock,
):
    """A metric with metric_value: null on Ledger's side must be skipped
    entirely -- never recorded as a fabricated 0 (code-quality.md: 'a
    value that couldn't be computed shows as missing, never silently as
    zero')."""
    payload = {
        "metrics": [
            {
                "metric_name": "cash_on_hand",
                "metric_value": 250_000.0,
                "metric_unit": "usd",
                "period_id": "2026-12",
                "delta_percent": -4.2,
                "delta_absolute": -11_000.0,
                "comparison_type": "month_over_month",
            },
            {
                "metric_name": "runway_months",
                "metric_value": None,
                "metric_unit": "months",
                "period_id": "2026-12",
                "delta_percent": None,
                "delta_absolute": None,
                "comparison_type": None,
            },
        ],
        "period_id": "2026-12",
        "organization_id": "org-acme",
    }
    _mock_ledger_summary(respx_mock, payload)
    company_id = _create_company()

    resp = client.post(f"/companies/{company_id}/kpis/ledger-sync")

    assert resp.status_code == 200
    kpis = {f["kpi"] for f in resp.json()["figures"]}
    assert kpis == {"cash_on_hand"}
    assert "runway_months" not in kpis

    trend_resp = client.get(f"/companies/{company_id}/kpis/runway_months/trend")
    assert trend_resp.json()["readings"] == []


def test_sync_404s_for_unknown_company():
    resp = client.post("/companies/does-not-exist/kpis/ledger-sync")
    assert resp.status_code == 404


def test_sync_requires_authentication():
    company_id = _create_company()
    app.dependency_overrides.pop(require_ainative_user, None)

    resp = client.post(f"/companies/{company_id}/kpis/ledger-sync")

    assert resp.status_code == 401


def test_sync_returns_503_when_the_ledger_service_is_unreachable(respx_mock):
    respx_mock.get("https://api.ainative.studio/api/v1/ledger/kpis/summary").mock(
        side_effect=httpx.ConnectError("connection refused")
    )
    company_id = _create_company()

    resp = client.post(f"/companies/{company_id}/kpis/ledger-sync")

    assert resp.status_code == 503


def test_sync_is_scoped_to_its_own_company_row_level_security(respx_mock):
    """Row-level security: syncing company A must never create or
    overwrite readings reachable through company B's id, even though both
    share the same process-wide kpi_history_store."""
    _mock_ledger_summary(respx_mock)
    company_a = _create_company("Acme Inc")
    company_b = _create_company("Beta Co")

    client.post(f"/companies/{company_a}/kpis/ledger-sync")

    resp_b = client.get(f"/companies/{company_b}/kpis/cash_on_hand/trend")
    assert resp_b.status_code == 200
    assert resp_b.json()["readings"] == []

    resp_a = client.get(f"/companies/{company_a}/kpis/cash_on_hand/trend")
    assert resp_a.json()["readings"][0]["value"] == 250_000.0


def test_get_ledger_summary_calls_the_real_ledger_endpoint(respx_mock):
    """Unit-level check on the connector client itself: it must call
    core's real, documented summary endpoint (the 'Code to reuse'
    endpoint named on the issue), not an invented path."""
    route = respx_mock.get(
        "https://api.ainative.studio/api/v1/ledger/kpis/summary"
    ).mock(return_value=httpx.Response(200, json=SUMMARY_RESPONSE))

    import asyncio

    result = asyncio.run(ledger_kpis_module.get_kpi_summary())

    assert route.called
    assert result["organization_id"] == "org-acme"


def test_get_ledger_summary_raises_typed_error_on_failure(respx_mock):
    respx_mock.get("https://api.ainative.studio/api/v1/ledger/kpis/summary").mock(
        return_value=httpx.Response(503)
    )

    with pytest.raises(LedgerKpisError):
        asyncio.run(ledger_kpis_module.get_kpi_summary())


def test_get_ledger_summary_sends_no_api_key_header_when_unset(respx_mock):
    route = respx_mock.get("https://api.ainative.studio/api/v1/ledger/kpis/summary").mock(
        return_value=httpx.Response(200, json=SUMMARY_RESPONSE)
    )
    original_key = settings.ainative_api_key
    settings.ainative_api_key = ""
    try:
        asyncio.run(ledger_kpis_module.get_kpi_summary())
    finally:
        settings.ainative_api_key = original_key

    assert "X-API-Key" not in route.calls[0].request.headers


def test_get_ledger_summary_passes_period_id_as_a_query_param(respx_mock):
    route = respx_mock.get(
        "https://api.ainative.studio/api/v1/ledger/kpis/summary", params={"period_id": "2026-11"}
    ).mock(return_value=httpx.Response(200, json=SUMMARY_RESPONSE))

    asyncio.run(ledger_kpis_module.get_kpi_summary(period_id="2026-11"))

    assert route.called


def test_get_trends_calls_the_real_ledger_trends_endpoint(respx_mock):
    """Unit-level check on the connector client itself: it must call
    core's real, documented trends endpoint (the 'Code to reuse'
    endpoint named on the issue), not an invented path, and must
    comma-join metric names per Ledger's own contract."""
    trends_response = {
        "metric_name": "cash_on_hand",
        "points": [{"period_id": "2026-11", "value": 260_000.0}],
    }
    route = respx_mock.get(
        "https://api.ainative.studio/api/v1/ledger/kpis/trends",
        params={"metrics": "cash_on_hand,burn_rate"},
    ).mock(return_value=httpx.Response(200, json=trends_response))

    result = asyncio.run(
        ledger_kpis_module.get_trends(["cash_on_hand", "burn_rate"])
    )

    assert route.called
    assert result == trends_response


def test_get_trends_passes_months_as_a_query_param_when_given(respx_mock):
    route = respx_mock.get(
        "https://api.ainative.studio/api/v1/ledger/kpis/trends",
        params={"metrics": "cash_on_hand", "months": "6"},
    ).mock(return_value=httpx.Response(200, json={"points": []}))

    asyncio.run(ledger_kpis_module.get_trends(["cash_on_hand"], months=6))

    assert route.called


def test_get_trends_omits_months_when_not_given(respx_mock):
    route = respx_mock.get("https://api.ainative.studio/api/v1/ledger/kpis/trends").mock(
        return_value=httpx.Response(200, json={"points": []})
    )

    asyncio.run(ledger_kpis_module.get_trends(["cash_on_hand"]))

    assert "months" not in route.calls[0].request.url.params


def test_get_trends_raises_typed_error_on_non_2xx_response(respx_mock):
    respx_mock.get("https://api.ainative.studio/api/v1/ledger/kpis/trends").mock(
        return_value=httpx.Response(500, json={"detail": "internal error"})
    )

    with pytest.raises(LedgerKpisError):
        asyncio.run(ledger_kpis_module.get_trends(["cash_on_hand"]))


def test_get_trends_raises_typed_error_on_network_failure(respx_mock):
    respx_mock.get("https://api.ainative.studio/api/v1/ledger/kpis/trends").mock(
        side_effect=httpx.ConnectError("connection refused")
    )

    with pytest.raises(LedgerKpisError):
        asyncio.run(ledger_kpis_module.get_trends(["cash_on_hand"]))
