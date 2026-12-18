"""SD-90: thin client for core's existing ZeroMemory remember action
(app/connectors/zeromemory_client.py).

This connector has no dedicated test coverage elsewhere in the suite --
these tests exercise remember()'s success path (with and without the
optional tags/metadata) and every documented failure mode (non-2xx
response, network failure) directly against the module, using respx to
mock core's HTTP endpoint exactly as the module's own docstring
describes it.
"""
import asyncio

import httpx
import pytest

from app.config import settings
from app.connectors.zeromemory_client import ZeroMemoryError, remember

REMEMBER_URL = "https://api.ainative.studio/api/v1/public/memory/v2/remember"


def test_remember_returns_the_stored_memory_record(respx_mock):
    respx_mock.post(REMEMBER_URL).mock(
        return_value=httpx.Response(201, json={"memory_id": "mem_1", "stored": True})
    )

    result = asyncio.run(
        remember(content="We agreed to ship by Friday", entity_id="company-1", namespace="global")
    )

    assert result == {"memory_id": "mem_1", "stored": True}


def test_remember_sends_content_entity_id_and_namespace(respx_mock):
    route = respx_mock.post(REMEMBER_URL).mock(
        return_value=httpx.Response(201, json={"memory_id": "mem_1"})
    )

    asyncio.run(
        remember(
            content="We agreed to ship by Friday",
            entity_id="company-1",
            namespace="project:proj-1",
        )
    )

    import json as _json

    payload = _json.loads(route.calls[0].request.content)
    assert payload == {
        "content": "We agreed to ship by Friday",
        "entity_id": "company-1",
        "namespace": "project:proj-1",
    }


def test_remember_includes_tags_when_given(respx_mock):
    route = respx_mock.post(REMEMBER_URL).mock(
        return_value=httpx.Response(201, json={"memory_id": "mem_1"})
    )

    asyncio.run(
        remember(
            content="note",
            entity_id="company-1",
            namespace="global",
            tags=["commitment", "sales"],
        )
    )

    import json as _json

    payload = _json.loads(route.calls[0].request.content)
    assert payload["tags"] == ["commitment", "sales"]


def test_remember_includes_metadata_when_given(respx_mock):
    route = respx_mock.post(REMEMBER_URL).mock(
        return_value=httpx.Response(201, json={"memory_id": "mem_1"})
    )

    asyncio.run(
        remember(
            content="note",
            entity_id="company-1",
            namespace="global",
            metadata={"source": "commitments"},
        )
    )

    import json as _json

    payload = _json.loads(route.calls[0].request.content)
    assert payload["metadata"] == {"source": "commitments"}


def test_remember_omits_tags_and_metadata_when_not_given(respx_mock):
    route = respx_mock.post(REMEMBER_URL).mock(
        return_value=httpx.Response(201, json={"memory_id": "mem_1"})
    )

    asyncio.run(remember(content="note", entity_id="company-1", namespace="global"))

    import json as _json

    payload = _json.loads(route.calls[0].request.content)
    assert "tags" not in payload
    assert "metadata" not in payload


def test_remember_sends_the_configured_api_key_header(respx_mock):
    route = respx_mock.post(REMEMBER_URL).mock(
        return_value=httpx.Response(201, json={"memory_id": "mem_1"})
    )
    original_key = settings.ainative_api_key
    settings.ainative_api_key = "test-api-key-123"
    try:
        asyncio.run(remember(content="note", entity_id="company-1", namespace="global"))
    finally:
        settings.ainative_api_key = original_key

    assert route.calls[0].request.headers["X-API-Key"] == "test-api-key-123"


def test_remember_raises_typed_error_on_non_2xx_response(respx_mock):
    respx_mock.post(REMEMBER_URL).mock(
        return_value=httpx.Response(400, json={"detail": "invalid namespace"})
    )

    with pytest.raises(ZeroMemoryError):
        asyncio.run(remember(content="note", entity_id="company-1", namespace="bogus"))


def test_remember_raises_typed_error_on_network_failure(respx_mock):
    respx_mock.post(REMEMBER_URL).mock(side_effect=httpx.ConnectError("connection refused"))

    with pytest.raises(ZeroMemoryError):
        asyncio.run(remember(content="note", entity_id="company-1", namespace="global"))


def test_remember_raises_typed_error_on_timeout(respx_mock):
    respx_mock.post(REMEMBER_URL).mock(side_effect=httpx.TimeoutException("timed out"))

    with pytest.raises(ZeroMemoryError):
        asyncio.run(remember(content="note", entity_id="company-1", namespace="global"))
