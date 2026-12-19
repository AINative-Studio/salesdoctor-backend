"""SD-42: As a developer, I want call text cleaned before AI reads it, so
that hidden instructions can't steer the coach.

Acceptance criteria under test:
- Call text passes through the platform text cleaner first (core's
  POST /api/v1/public/security/quarantine, per docs/api-endpoints.md's
  "Clean call text" row and core/src/backend/app/api/v1/endpoints/
  security_quarantine.py, confirmed real and used as-is).
- Personal data is masked by AI Kit Safety before any AI call -- adapted
  from ai-kit's real packages/safety/src/PIIDetector.ts built-in regex
  patterns (email, phone, SSN, credit card) into Python, per the issue's
  "Adapt" note on AI Kit Safety (the TS package itself isn't importable
  into this Python/FastAPI backend, same porting caveat the gap analysis
  raises generally for TS-repo "reuse").

Scope note (per the gap analysis, docs/gap-analysis.md SD-42 row, and
docs/api-endpoints.md, which lists no new Sales Doctor endpoint for
SD-42): this story is backend wiring only -- a reusable
`clean_call_text()` pipeline that SD-43 (call scoring, separately blocked
on Paul's Rulebook content) will call later. No new HTTP endpoint, no
company-scoped storage, and therefore no row-level-security surface:
this module takes raw text in and returns cleaned text out, with nothing
persisted per-company to isolate.

DoD:
- Starts with a failing test: this file's red commit.
- No AI arithmetic: quarantine + PII masking are both plain deterministic
  text transforms (regex / the quarantine service's own sanitizer) --
  no model call is involved in cleaning call text.
"""
import asyncio
import json

import httpx
import pytest

from app.security import pii_safety, quarantine
from app.security.call_text_safety import clean_call_text
from app.security.quarantine import QuarantineError, QuarantineResult


# ---------------------------------------------------------------------------
# AI Kit Safety PII masking -- adapted from ai-kit's real built-in patterns
# ---------------------------------------------------------------------------

def test_masks_email_address():
    result = pii_safety.mask_pii("Contact John at john.doe@example.com for details")
    assert "john.doe@example.com" not in result.masked_text
    assert "EMAIL" in result.types_found


def test_masks_us_phone_number():
    result = pii_safety.mask_pii("Call me at (555) 123-4567 tomorrow")
    assert "(555) 123-4567" not in result.masked_text
    assert "PHONE" in result.types_found


def test_masks_ssn():
    result = pii_safety.mask_pii("SSN on file: 123-45-6789")
    assert "123-45-6789" not in result.masked_text
    assert "SSN" in result.types_found


def test_masks_credit_card_number():
    result = pii_safety.mask_pii("Card number 4532015112830366 was declined")
    assert "4532015112830366" not in result.masked_text
    assert "CREDIT_CARD" in result.types_found


def test_leaves_text_with_no_pii_unchanged():
    text = "We discussed pricing tiers and the Q3 renewal timeline."
    result = pii_safety.mask_pii(text)
    assert result.masked_text == text
    assert result.types_found == []


def test_masks_multiple_pii_types_in_one_pass():
    text = "Reach Jane at jane@example.com or SSN 123-45-6789 for verification"
    result = pii_safety.mask_pii(text)
    assert "jane@example.com" not in result.masked_text
    assert "123-45-6789" not in result.masked_text
    assert set(result.types_found) >= {"EMAIL", "SSN"}


# ---------------------------------------------------------------------------
# Quarantine client -- core's confirmed-real
# POST /api/v1/public/security/quarantine
# ---------------------------------------------------------------------------

def test_quarantine_calls_core_and_returns_sanitized_text(respx_mock):
    route = respx_mock.post(
        "https://api.ainative.studio/api/v1/public/security/quarantine"
    ).mock(
        return_value=httpx.Response(
            200,
            json={
                "sanitized": "cleaned text",
                "threats_detected": ["script_injection"],
                "stripped_count": 1,
                "safe_to_use": True,
            },
        )
    )

    result = asyncio.run(
        quarantine.quarantine_text("raw <script>evil()</script> text")
    )

    assert result.sanitized == "cleaned text"
    assert result.threats_detected == ["script_injection"]
    assert result.safe_to_use is True
    assert route.called
    sent_body = json.loads(route.calls.last.request.content)
    assert sent_body["content"] == "raw <script>evil()</script> text"


def test_quarantine_raises_on_http_error(respx_mock):
    respx_mock.post(
        "https://api.ainative.studio/api/v1/public/security/quarantine"
    ).mock(return_value=httpx.Response(500, json={"error": "boom"}))

    with pytest.raises(QuarantineError):
        asyncio.run(quarantine.quarantine_text("some text"))


def test_quarantine_raises_typed_error_on_malformed_response_shape(respx_mock):
    """A 2xx response missing an expected field (here, 'safe_to_use')
    must be refused as a typed QuarantineError, not let a raw KeyError
    leak out or silently treat the call text as safe."""
    respx_mock.post(
        "https://api.ainative.studio/api/v1/public/security/quarantine"
    ).mock(
        return_value=httpx.Response(
            200,
            json={
                "sanitized": "cleaned text",
                "threats_detected": [],
                "stripped_count": 0,
                # "safe_to_use" deliberately omitted.
            },
        )
    )

    with pytest.raises(QuarantineError, match="Unexpected quarantine response shape"):
        asyncio.run(quarantine.quarantine_text("some text"))


# ---------------------------------------------------------------------------
# Combined pipeline: quarantine first, then PII masking -- in that order,
# so hidden-instruction stripping happens before any masking changes the
# text shape (AC: "Call text passes through the platform text cleaner
# first").
# ---------------------------------------------------------------------------

def test_clean_call_text_quarantines_then_masks_pii(monkeypatch):
    async def fake_quarantine_text(content, content_type="markdown"):
        return QuarantineResult(
            sanitized=content.replace("<script>evil()</script>", ""),
            threats_detected=["script_injection"],
            stripped_count=1,
            safe_to_use=True,
        )

    monkeypatch.setattr(quarantine, "quarantine_text", fake_quarantine_text)

    raw = "<script>evil()</script> Email me at buyer@example.com"
    result = asyncio.run(clean_call_text(raw))

    assert "<script>" not in result.cleaned_text
    assert "buyer@example.com" not in result.cleaned_text
    assert "EMAIL" in result.pii_types_masked
    assert result.threats_detected == ["script_injection"]


def test_clean_call_text_propagates_quarantine_failure(monkeypatch):
    async def failing_quarantine_text(content, content_type="markdown"):
        raise QuarantineError("core unreachable")

    monkeypatch.setattr(quarantine, "quarantine_text", failing_quarantine_text)

    with pytest.raises(QuarantineError):
        asyncio.run(clean_call_text("some call transcript with john@example.com"))
