"""SD-09: unit coverage for app/connectors/google_oauth.py's own edge
cases not already exercised end-to-end through tests/test_oauth_connections.py
(malformed state shapes, and a network failure talking to Google's revoke
endpoint).
"""
import asyncio

import httpx
import pytest
import respx

from app.connectors.google_oauth import decode_state, revoke_token


def test_decode_state_rejects_a_state_with_no_separator():
    with pytest.raises(ValueError):
        decode_state("not-a-valid-state-at-all")


def test_decode_state_rejects_a_state_with_an_unparseable_payload():
    # Valid signature-looking shape (one "." separator) but a payload that
    # is not valid base64/JSON once decoded.
    from app.connectors.google_oauth import _state_secret
    import hashlib
    import hmac

    bogus_payload_b64 = "not-valid-base64-json!!"
    signature = hmac.new(
        _state_secret(), bogus_payload_b64.encode("ascii"), hashlib.sha256
    ).hexdigest()

    with pytest.raises(ValueError):
        decode_state(f"{bogus_payload_b64}.{signature}")


def test_revoke_token_returns_false_on_network_error():
    with respx.mock:
        respx.post("https://oauth2.googleapis.com/revoke").mock(
            side_effect=httpx.ConnectError("boom")
        )
        result = asyncio.run(revoke_token("some-token"))
    assert result is False
