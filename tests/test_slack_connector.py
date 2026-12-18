"""SD-57: As an owner, I want to connect Slack, so that moves reach
people there.

Acceptance criteria under test:
- Slack connects through the existing platform connection (SD-08's
  credential vault, scoped by company_id — same pattern as HubSpot and
  Stripe).
- It reads only approved private channels.

Definition of done also covered here:
- Starts with a failing test (this file)
- Read-only connectors (every Slack call made is a GET)
- No AI arithmetic
- Row-level security test passes (company isolation of the approved
  channel allow-list and of rows read from Slack)
"""
import asyncio

import httpx

from app.connectors.registry import CONNECTOR_REGISTRY
from app.connectors.slack import SlackConnector
from app.stores.slack_channel_allowlist import (
    approve_channel,
    approved_channels_for_company,
    is_channel_approved,
    revoke_channel,
    set_approved_channels,
    slack_channel_allowlist_store,
)

CONVERSATIONS_LIST_PAGE = {
    "ok": True,
    "channels": [
        {"id": "C_APPROVED", "name": "approved-channel", "is_private": True},
        {"id": "C_NOT_APPROVED", "name": "not-approved-channel", "is_private": True},
        {"id": "C_PUBLIC", "name": "general", "is_private": False},
    ],
}


def _history_page(channel_id: str, messages: list[dict]) -> dict:
    return {"ok": True, "messages": messages}


def _mock_slack_api(respx_mock, api_key: str = "xoxb-test-token"):
    respx_mock.get(
        "https://slack.com/api/conversations.list",
        headers={"Authorization": f"Bearer {api_key}"},
    ).mock(return_value=httpx.Response(200, json=CONVERSATIONS_LIST_PAGE))
    respx_mock.get(
        "https://slack.com/api/conversations.history",
        headers={"Authorization": f"Bearer {api_key}"},
        params={"channel": "C_APPROVED"},
    ).mock(
        return_value=httpx.Response(
            200,
            json=_history_page(
                "C_APPROVED",
                [{"ts": "1.1", "text": "hello from an approved channel", "user": "U1"}],
            ),
        )
    )


def setup_function():
    slack_channel_allowlist_store.clear()


def teardown_function():
    slack_channel_allowlist_store.clear()


async def _collect(connector: SlackConnector) -> list[dict]:
    return [row async for row in connector.fetch_rows()]


def test_slack_is_registered_under_the_shared_connector_contract():
    assert CONNECTOR_REGISTRY.get("slack") is SlackConnector


def test_fetch_rows_only_reads_approved_private_channels(respx_mock):
    """AC: 'It reads only approved private channels.'

    C_NOT_APPROVED is a private channel but never approved for this
    company — no message from it should ever be yielded, and
    conversations.history must never even be called for it.
    """
    set_approved_channels("company-x", ["C_APPROVED"])
    _mock_slack_api(respx_mock)
    connector = SlackConnector(api_key="xoxb-test-token", company_id="company-x")

    rows = asyncio.run(_collect(connector))

    channel_ids = {row["channel_id"] for row in rows}
    assert channel_ids == {"C_APPROVED"}
    history_calls = [
        call
        for call in respx_mock.calls
        if "conversations.history" in str(call.request.url)
    ]
    for call in history_calls:
        assert "channel=C_NOT_APPROVED" not in str(call.request.url)
        assert "channel=C_PUBLIC" not in str(call.request.url)


def test_fetch_rows_never_reads_a_public_channel_even_if_approved(respx_mock):
    """AC: 'approved PRIVATE channels' — a public channel id placed in the
    allow-list by mistake must still never be read; is_private is checked
    independently of the allow-list."""
    set_approved_channels("company-x", ["C_APPROVED", "C_PUBLIC"])
    _mock_slack_api(respx_mock)
    connector = SlackConnector(api_key="xoxb-test-token", company_id="company-x")

    rows = asyncio.run(_collect(connector))

    channel_ids = {row["channel_id"] for row in rows}
    assert "C_PUBLIC" not in channel_ids


def test_fetch_rows_with_no_approved_channels_yields_nothing(respx_mock):
    _mock_slack_api(respx_mock)
    connector = SlackConnector(api_key="xoxb-test-token", company_id="company-x")

    rows = asyncio.run(_collect(connector))

    assert rows == []


def test_fetch_rows_only_ever_issues_get_requests(respx_mock):
    """DoD: Read-only connectors — never write/create/update/delete."""
    set_approved_channels("company-x", ["C_APPROVED"])
    _mock_slack_api(respx_mock)
    connector = SlackConnector(api_key="xoxb-test-token", company_id="company-x")

    asyncio.run(_collect(connector))

    for call in respx_mock.calls:
        assert call.request.method == "GET"


def test_fetch_rows_with_no_api_key_raises_without_calling_slack(respx_mock):
    connector = SlackConnector(api_key=None, company_id="company-x")

    try:
        asyncio.run(_collect(connector))
        raised = False
    except ValueError:
        raised = True

    assert raised
    assert respx_mock.calls == []


def test_test_connection_true_when_slack_is_reachable(respx_mock):
    respx_mock.get(
        "https://slack.com/api/conversations.list",
        headers={"Authorization": "Bearer xoxb-test-token"},
    ).mock(return_value=httpx.Response(200, json=CONVERSATIONS_LIST_PAGE))

    connector = SlackConnector(api_key="xoxb-test-token", company_id="company-x")

    assert asyncio.run(connector.test_connection()) is True


def test_test_connection_false_when_no_api_key_configured():
    connector = SlackConnector(api_key=None, company_id="company-x")

    assert asyncio.run(connector.test_connection()) is False


def test_test_connection_false_when_slack_reports_not_ok(respx_mock):
    respx_mock.get("https://slack.com/api/conversations.list").mock(
        return_value=httpx.Response(200, json={"ok": False, "error": "invalid_auth"})
    )
    connector = SlackConnector(api_key="xoxb-bad-token", company_id="company-x")

    assert asyncio.run(connector.test_connection()) is False


def test_test_connection_false_on_non_200_response(respx_mock):
    respx_mock.get("https://slack.com/api/conversations.list").mock(
        return_value=httpx.Response(401, json={"ok": False, "error": "invalid_auth"})
    )
    connector = SlackConnector(api_key="xoxb-bad-token", company_id="company-x")

    assert asyncio.run(connector.test_connection()) is False


def test_test_connection_false_on_network_error(respx_mock):
    respx_mock.get("https://slack.com/api/conversations.list").mock(
        side_effect=httpx.ConnectError("boom")
    )
    connector = SlackConnector(api_key="xoxb-test-token", company_id="company-x")

    assert asyncio.run(connector.test_connection()) is False


def test_approved_channels_are_isolated_per_company_row_level_security(respx_mock):
    """DoD: Row-level security test passes.

    Company A's approved channels must never leak into — or be read via
    — Company B's id, and Company B's sync must not read Company A's
    approved channel.
    """
    set_approved_channels("company-a", ["C_APPROVED"])
    # Company B never approved anything.
    _mock_slack_api(respx_mock)

    assert approved_channels_for_company("company-a") == {"C_APPROVED"}
    assert approved_channels_for_company("company-b") == set()

    connector_b = SlackConnector(api_key="xoxb-test-token", company_id="company-b")
    rows_b = asyncio.run(_collect(connector_b))
    assert rows_b == []


def test_fetch_rows_with_no_company_id_yields_nothing(respx_mock):
    """A connector built with no company_id has no allow-list to consult
    at all, so it must never read a channel it cannot scope."""
    _mock_slack_api(respx_mock)
    connector = SlackConnector(api_key="xoxb-test-token", company_id=None)

    rows = asyncio.run(_collect(connector))

    assert rows == []
    assert respx_mock.calls == []


def test_approve_channel_adds_to_the_companys_set():
    approve_channel("company-x", "C_A")
    approve_channel("company-x", "C_B")

    assert approved_channels_for_company("company-x") == {"C_A", "C_B"}
    assert is_channel_approved("company-x", "C_A") is True
    assert is_channel_approved("company-x", "C_NOT_APPROVED") is False


def test_approve_channel_is_idempotent():
    approve_channel("company-x", "C_A")
    approve_channel("company-x", "C_A")

    assert approved_channels_for_company("company-x") == {"C_A"}


def test_revoke_channel_removes_a_previously_approved_channel():
    approve_channel("company-x", "C_A")
    approve_channel("company-x", "C_B")

    revoke_channel("company-x", "C_A")

    assert approved_channels_for_company("company-x") == {"C_B"}


def test_revoke_channel_never_approved_is_a_safe_no_op():
    revoke_channel("company-x", "C_NEVER_APPROVED")

    assert approved_channels_for_company("company-x") == set()
