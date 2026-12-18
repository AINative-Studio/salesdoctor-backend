"""SD-27: As a CEO, I want GRR, NRR and CAC on the scorecard, so that I
see retention and acquisition cost.

SD-15's original StripeConnector (app/connectors/stripe_connector.py)
stored only `status`/`customer` for each synced subscription — enough
for SD-31a's churn-risk signal, but not enough to compute Monthly
Recurring Revenue. GRR/NRR (this story) need each subscription's billed
`amount`, billing `interval`, `created` time and `canceled_at` time, all
of which Stripe's own `/v1/subscriptions` response already carries
(https://stripe.com/docs/api/subscriptions/object) — this is an
additive extension of the same read-only GET call SD-15 already makes,
not a new endpoint or a new scope.

This file covers only the new fields; SD-15's original
tests/test_stripe_connector.py is left untouched and must keep passing
unmodified (the new fields are additive and do not change any field
SD-15's tests already assert on).
"""
import asyncio

import httpx

from app.connectors.stripe_connector import StripeConnector
from app.stores.crm_records import crm_records_store

SUBSCRIPTIONS_PAGE_WITH_BILLING_FIELDS = {
    "object": "list",
    "data": [
        {
            "id": "sub_1",
            "object": "subscription",
            "status": "active",
            "customer": "cus_1",
            "created": 1748736000,  # 2025-06-01T00:00:00Z
            "canceled_at": None,
            "current_period_start": 1748736000,
            "current_period_end": 1751328000,
            "items": {
                "data": [
                    {
                        "price": {
                            "unit_amount": 10000,
                            "currency": "usd",
                            "recurring": {"interval": "month"},
                        },
                        "quantity": 1,
                    }
                ]
            },
        },
        {
            "id": "sub_2",
            "object": "subscription",
            "status": "canceled",
            "customer": "cus_2",
            "created": 1735689600,  # 2025-01-01T00:00:00Z
            "canceled_at": 1748822400,  # 2025-06-02T00:00:00Z
            "current_period_start": 1746057600,
            "current_period_end": 1748736000,
            "items": {
                "data": [
                    {
                        "price": {
                            "unit_amount": 120000,
                            "currency": "usd",
                            "recurring": {"interval": "year"},
                        },
                        "quantity": 1,
                    }
                ]
            },
        },
    ],
    "has_more": False,
}

EMPTY_CHARGES_PAGE = {"object": "list", "data": [], "has_more": False}


def setup_function():
    crm_records_store.clear()


def teardown_function():
    crm_records_store.clear()


async def _collect(connector: StripeConnector) -> list[dict]:
    return [row async for row in connector.fetch_rows()]


def test_fetch_rows_captures_billing_fields_needed_for_mrr(respx_mock):
    """SD-27: each synced subscription row must carry enough to compute
    MRR — amount, currency, interval, created, canceled_at."""
    respx_mock.get("https://api.stripe.com/v1/subscriptions").mock(
        return_value=httpx.Response(200, json=SUBSCRIPTIONS_PAGE_WITH_BILLING_FIELDS)
    )
    respx_mock.get("https://api.stripe.com/v1/charges").mock(
        return_value=httpx.Response(200, json=EMPTY_CHARGES_PAGE)
    )
    connector = StripeConnector(api_key="rk_test_readonly_123456", company_id="company-x")

    rows = asyncio.run(_collect(connector))
    subs = {row["external_id"]: row for row in rows if row["record_type"] == "subscription"}

    monthly_sub = subs["sub_1"]
    assert monthly_sub["amount"] == 10000
    assert monthly_sub["currency"] == "usd"
    assert monthly_sub["interval"] == "month"
    assert monthly_sub["created"] == "2025-06-01T00:00:00+00:00"
    assert monthly_sub["canceled_at"] is None

    annual_sub = subs["sub_2"]
    assert annual_sub["amount"] == 120000
    assert annual_sub["interval"] == "year"
    assert annual_sub["created"] == "2025-01-01T00:00:00+00:00"
    assert annual_sub["canceled_at"] == "2025-06-02T00:00:00+00:00"


def test_fetch_rows_still_only_ever_issues_get_requests(respx_mock):
    """DoD: Read-only connectors — unaffected by the new fields."""
    respx_mock.get("https://api.stripe.com/v1/subscriptions").mock(
        return_value=httpx.Response(200, json=SUBSCRIPTIONS_PAGE_WITH_BILLING_FIELDS)
    )
    respx_mock.get("https://api.stripe.com/v1/charges").mock(
        return_value=httpx.Response(200, json=EMPTY_CHARGES_PAGE)
    )
    connector = StripeConnector(api_key="rk_test_readonly_123456", company_id="company-x")

    asyncio.run(_collect(connector))

    for call in respx_mock.calls:
        assert call.request.method == "GET"


def test_fetch_rows_handles_a_subscription_with_no_billing_item_gracefully(respx_mock):
    """A subscription with no price/items data (unexpected but possible)
    must not crash the sync — it stores None for amount/interval rather
    than raising."""
    page = {
        "object": "list",
        "data": [
            {
                "id": "sub_3",
                "object": "subscription",
                "status": "active",
                "customer": "cus_3",
                "created": 1748736000,
                "canceled_at": None,
                "items": {"data": []},
            }
        ],
        "has_more": False,
    }
    respx_mock.get("https://api.stripe.com/v1/subscriptions").mock(
        return_value=httpx.Response(200, json=page)
    )
    respx_mock.get("https://api.stripe.com/v1/charges").mock(
        return_value=httpx.Response(200, json=EMPTY_CHARGES_PAGE)
    )
    connector = StripeConnector(api_key="rk_test_readonly_123456", company_id="company-x")

    rows = asyncio.run(_collect(connector))

    sub_row = next(row for row in rows if row["external_id"] == "sub_3")
    assert sub_row["amount"] is None
    assert sub_row["interval"] is None
