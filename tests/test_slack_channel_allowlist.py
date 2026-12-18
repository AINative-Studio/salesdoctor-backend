"""SD-57: As an owner, I want to connect Slack, so that moves reach
people there.

Covers the HTTP surface for the allow-list half of the AC ("It reads
only approved private channels") plus the end-to-end sync path reusing
the existing platform connection (SD-08's credential vault) for the
connect half of the AC.

Endpoints:
- GET /companies/{id}/connections/slack/approved-channels
- PUT /companies/{id}/connections/slack/approved-channels

Definition of done also covered here:
- Starts with a failing test (this file)
- Row-level security test passes (company isolation of the allow-list,
  at the HTTP layer)
"""
import uuid

import httpx
from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.credential_vault import encrypt_value, mask_value
from app.main import app
from app.stores.companies import companies_store
from app.stores.connection_credentials import connection_credentials_store
from app.stores.slack_channel_allowlist import slack_channel_allowlist_store
from app.stores.sync_runs import sync_runs_store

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

CONVERSATIONS_LIST_PAGE = {
    "ok": True,
    "channels": [
        {"id": "C_APPROVED", "name": "approved-channel", "is_private": True},
        {"id": "C_NOT_APPROVED", "name": "not-approved-channel", "is_private": True},
    ],
}


def _override_verified_user():
    return VERIFIED_USER


def setup_function():
    companies_store.clear()
    connection_credentials_store.clear()
    slack_channel_allowlist_store.clear()
    sync_runs_store.clear()
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    connection_credentials_store.clear()
    slack_channel_allowlist_store.clear()
    sync_runs_store.clear()


def _create_company(name: str = "Acme Inc") -> str:
    resp = client.post("/companies", json={"name": name})
    return resp.json()["id"]


def _save_slack_key(company_id: str, api_key: str = "xoxb-test-token") -> None:
    connection_credentials_store[(company_id, "slack")] = {
        "tool": "slack",
        "encrypted_value": encrypt_value(api_key),
        "masked_value": mask_value(api_key),
    }


def test_get_approved_channels_starts_empty():
    company_id = _create_company()
    resp = client.get(f"/companies/{company_id}/connections/slack/approved-channels")

    assert resp.status_code == 200
    assert resp.json() == {"channel_ids": []}


def test_put_approved_channels_saves_and_returns_them():
    company_id = _create_company()
    resp = client.put(
        f"/companies/{company_id}/connections/slack/approved-channels",
        json={"channel_ids": ["C_APPROVED", "C_OTHER"]},
    )

    assert resp.status_code == 200
    assert sorted(resp.json()["channel_ids"]) == ["C_APPROVED", "C_OTHER"]

    follow_up = client.get(f"/companies/{company_id}/connections/slack/approved-channels")
    assert sorted(follow_up.json()["channel_ids"]) == ["C_APPROVED", "C_OTHER"]


def test_put_approved_channels_replaces_the_previous_set():
    company_id = _create_company()
    client.put(
        f"/companies/{company_id}/connections/slack/approved-channels",
        json={"channel_ids": ["C_OLD"]},
    )
    resp = client.put(
        f"/companies/{company_id}/connections/slack/approved-channels",
        json={"channel_ids": ["C_NEW"]},
    )

    assert resp.json()["channel_ids"] == ["C_NEW"]


def test_approved_channels_unknown_company_returns_404():
    resp = client.get(f"/companies/{uuid.uuid4()}/connections/slack/approved-channels")
    assert resp.status_code == 404

    put_resp = client.put(
        f"/companies/{uuid.uuid4()}/connections/slack/approved-channels",
        json={"channel_ids": ["C_X"]},
    )
    assert put_resp.status_code == 404


def test_approved_channels_require_authentication():
    company_id = _create_company()
    app.dependency_overrides.pop(require_ainative_user, None)

    resp = client.get(f"/companies/{company_id}/connections/slack/approved-channels")
    assert resp.status_code == 401


def test_approved_channels_are_isolated_per_company_row_level_security():
    """DoD: Row-level security test passes."""
    company_a = _create_company("Company A")
    company_b = _create_company("Company B")

    client.put(
        f"/companies/{company_a}/connections/slack/approved-channels",
        json={"channel_ids": ["C_A_ONLY"]},
    )

    resp_b = client.get(f"/companies/{company_b}/connections/slack/approved-channels")
    assert resp_b.json()["channel_ids"] == []

    resp_a = client.get(f"/companies/{company_a}/connections/slack/approved-channels")
    assert resp_a.json()["channel_ids"] == ["C_A_ONLY"]


def test_sync_endpoint_reuses_the_existing_platform_connection_and_reads_only_approved_channels(
    respx_mock,
):
    """End-to-end: AC 'Slack connects through the existing platform
    connection' (SD-08's credential vault, same PUT
    /companies/{id}/connections/{tool} every other connector uses) and AC
    'It reads only approved private channels'.
    """
    company_id = _create_company()
    _save_slack_key(company_id)
    client.put(
        f"/companies/{company_id}/connections/slack/approved-channels",
        json={"channel_ids": ["C_APPROVED"]},
    )

    respx_mock.get(
        "https://slack.com/api/conversations.list",
        headers={"Authorization": "Bearer xoxb-test-token"},
    ).mock(return_value=httpx.Response(200, json=CONVERSATIONS_LIST_PAGE))
    respx_mock.get(
        "https://slack.com/api/conversations.history",
        headers={"Authorization": "Bearer xoxb-test-token"},
        params={"channel": "C_APPROVED"},
    ).mock(
        return_value=httpx.Response(
            200, json={"ok": True, "messages": [{"ts": "1.1", "text": "hi", "user": "U1"}]}
        )
    )

    resp = client.post(f"/companies/{company_id}/connections/slack/sync")

    assert resp.status_code == 200
    body = resp.json()
    assert body["tool"] == "slack"
    assert body["rows_read"] == 1
    assert body["error"] is None

    history_calls = [
        call for call in respx_mock.calls if "conversations.history" in str(call.request.url)
    ]
    for call in history_calls:
        assert "channel=C_NOT_APPROVED" not in str(call.request.url)


def test_sync_endpoint_without_a_saved_key_reports_an_error_not_a_crash():
    company_id = _create_company()
    resp = client.post(f"/companies/{company_id}/connections/slack/sync")

    assert resp.status_code == 200
    body = resp.json()
    assert body["rows_read"] == 0
    assert body["error"] is not None
