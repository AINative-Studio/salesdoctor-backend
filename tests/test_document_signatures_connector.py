"""SD-75: thin client for core's document e-signature API
(app/connectors/document_signatures.py).

This connector has no dedicated test coverage elsewhere in the suite --
these tests exercise both calls' success paths and every documented
failure mode (non-2xx response, network failure) directly against the
module, using respx to mock core's HTTP endpoints exactly as the
module's own docstring describes them.
"""
import asyncio

import httpx
import pytest

from app.config import settings
from app.connectors.document_signatures import (
    DocumentSignatureError,
    create_signature_request,
    sign_request,
)

CREATE_URL = "https://api.ainative.studio/api/v1/signatures"


def _sign_url(reference: str) -> str:
    return f"https://api.ainative.studio/api/v1/signatures/{reference}/sign"


def test_create_signature_request_returns_the_created_record(respx_mock):
    respx_mock.post(CREATE_URL).mock(
        return_value=httpx.Response(
            201,
            json={
                "signing_reference": "sig_ref_abc",
                "document_id": "doc_1",
                "status": "pending",
            },
        )
    )

    result = asyncio.run(
        create_signature_request(
            document_id="doc_1",
            document_version="v1",
            signer_name="Jane Doe",
            signer_email="jane@example.com",
        )
    )

    assert result["signing_reference"] == "sig_ref_abc"
    assert result["status"] == "pending"


def test_create_signature_request_includes_document_hash_when_given(respx_mock):
    route = respx_mock.post(CREATE_URL).mock(
        return_value=httpx.Response(
            201, json={"signing_reference": "sig_ref_abc"}
        )
    )

    asyncio.run(
        create_signature_request(
            document_id="doc_1",
            document_version="v1",
            signer_name="Jane Doe",
            signer_email="jane@example.com",
            document_hash="sha256:deadbeef",
        )
    )

    import json as _json

    payload = _json.loads(route.calls[0].request.content)
    assert payload["document_hash"] == "sha256:deadbeef"


def test_create_signature_request_omits_document_hash_when_not_given(respx_mock):
    route = respx_mock.post(CREATE_URL).mock(
        return_value=httpx.Response(201, json={"signing_reference": "sig_ref_abc"})
    )

    asyncio.run(
        create_signature_request(
            document_id="doc_1",
            document_version="v1",
            signer_name="Jane Doe",
            signer_email="jane@example.com",
        )
    )

    import json as _json

    payload = _json.loads(route.calls[0].request.content)
    assert "document_hash" not in payload


def test_create_signature_request_sends_the_configured_api_key_header(respx_mock):
    route = respx_mock.post(CREATE_URL).mock(
        return_value=httpx.Response(201, json={"signing_reference": "sig_ref_abc"})
    )
    original_key = settings.ainative_api_key
    settings.ainative_api_key = "test-api-key-123"
    try:
        asyncio.run(
            create_signature_request(
                document_id="doc_1",
                document_version="v1",
                signer_name="Jane Doe",
                signer_email="jane@example.com",
            )
        )
    finally:
        settings.ainative_api_key = original_key

    assert route.calls[0].request.headers["X-API-Key"] == "test-api-key-123"


def test_create_signature_request_sends_no_api_key_header_when_unset(respx_mock):
    route = respx_mock.post(CREATE_URL).mock(
        return_value=httpx.Response(201, json={"signing_reference": "sig_ref_abc"})
    )
    original_key = settings.ainative_api_key
    settings.ainative_api_key = ""
    try:
        asyncio.run(
            create_signature_request(
                document_id="doc_1",
                document_version="v1",
                signer_name="Jane Doe",
                signer_email="jane@example.com",
            )
        )
    finally:
        settings.ainative_api_key = original_key

    assert "X-API-Key" not in route.calls[0].request.headers


def test_create_signature_request_raises_typed_error_on_non_2xx_response(respx_mock):
    respx_mock.post(CREATE_URL).mock(
        return_value=httpx.Response(422, json={"detail": "invalid document_id"})
    )

    with pytest.raises(DocumentSignatureError):
        asyncio.run(
            create_signature_request(
                document_id="doc_1",
                document_version="v1",
                signer_name="Jane Doe",
                signer_email="jane@example.com",
            )
        )


def test_create_signature_request_raises_typed_error_on_network_failure(respx_mock):
    respx_mock.post(CREATE_URL).mock(side_effect=httpx.ConnectError("connection refused"))

    with pytest.raises(DocumentSignatureError):
        asyncio.run(
            create_signature_request(
                document_id="doc_1",
                document_version="v1",
                signer_name="Jane Doe",
                signer_email="jane@example.com",
            )
        )


def test_create_signature_request_raises_typed_error_on_timeout(respx_mock):
    respx_mock.post(CREATE_URL).mock(side_effect=httpx.TimeoutException("timed out"))

    with pytest.raises(DocumentSignatureError):
        asyncio.run(
            create_signature_request(
                document_id="doc_1",
                document_version="v1",
                signer_name="Jane Doe",
                signer_email="jane@example.com",
            )
        )


def test_sign_request_returns_the_signed_record(respx_mock):
    respx_mock.post(_sign_url("sig_ref_abc")).mock(
        return_value=httpx.Response(
            200, json={"signing_reference": "sig_ref_abc", "signed_at": "2026-12-18T00:00:00Z"}
        )
    )

    result = asyncio.run(
        sign_request(signing_reference="sig_ref_abc", typed_full_name="Jane Doe")
    )

    assert result["signed_at"] == "2026-12-18T00:00:00Z"


def test_sign_request_includes_signature_fields_when_given(respx_mock):
    route = respx_mock.post(_sign_url("sig_ref_abc")).mock(
        return_value=httpx.Response(200, json={"signed_at": "now"})
    )

    asyncio.run(
        sign_request(
            signing_reference="sig_ref_abc",
            typed_full_name="Jane Doe",
            signature_fields={"initials": "JD"},
        )
    )

    import json as _json

    payload = _json.loads(route.calls[0].request.content)
    assert payload["signature_fields"] == {"initials": "JD"}


def test_sign_request_omits_signature_fields_when_not_given(respx_mock):
    route = respx_mock.post(_sign_url("sig_ref_abc")).mock(
        return_value=httpx.Response(200, json={"signed_at": "now"})
    )

    asyncio.run(sign_request(signing_reference="sig_ref_abc", typed_full_name="Jane Doe"))

    import json as _json

    payload = _json.loads(route.calls[0].request.content)
    assert "signature_fields" not in payload


def test_sign_request_raises_typed_error_on_non_2xx_response(respx_mock):
    respx_mock.post(_sign_url("sig_ref_abc")).mock(
        return_value=httpx.Response(404, json={"detail": "unknown signing reference"})
    )

    with pytest.raises(DocumentSignatureError):
        asyncio.run(sign_request(signing_reference="sig_ref_abc", typed_full_name="Jane Doe"))


def test_sign_request_raises_typed_error_on_network_failure(respx_mock):
    respx_mock.post(_sign_url("sig_ref_abc")).mock(
        side_effect=httpx.ConnectError("connection refused")
    )

    with pytest.raises(DocumentSignatureError):
        asyncio.run(sign_request(signing_reference="sig_ref_abc", typed_full_name="Jane Doe"))
