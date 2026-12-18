"""SD-42: As a developer, I want call text cleaned before AI reads it, so
that hidden instructions can't steer the coach.

Combines the two acceptance criteria into one pipeline:
1. Call text passes through the platform text cleaner first
   (app/security/quarantine.py -- core's quarantine endpoint).
2. Personal data is masked by AI Kit Safety before any AI call
   (app/security/pii_safety.py -- adapted PII masking).

Order matters: quarantine runs first, so hidden-instruction stripping
(zero-width Unicode, HTML/script injection, base64 blobs) happens before
PII masking ever touches the text -- masking a quarantined string can't
reintroduce anything quarantine would have stripped, but masking first
could leave a hidden-instruction payload sitting inside what looks like
already-"safe" text.

This module is intentionally the full extent of SD-42's scope: it
returns cleaned text ready for an AI call. It does not call any AI model
itself (DoD: "No AI arithmetic") and does not score, store, or persist
anything per-company -- SD-43 (call scoring against the Rulebook) is a
separate, currently-blocked story (docs/gap-analysis.md: blocked on
Paul's Rulebook content) and its scope is explicitly not absorbed here.
"""
from __future__ import annotations

from typing import List

from pydantic import BaseModel

from app.security import pii_safety, quarantine


class CleanedCallText(BaseModel):
    """Call text that has passed quarantine and PII masking, ready to be
    handed to an AI call."""

    cleaned_text: str
    threats_detected: List[str]
    pii_types_masked: List[str]


async def clean_call_text(raw_text: str) -> CleanedCallText:
    """Run `raw_text` through quarantine, then PII masking, in that
    fixed order (see module docstring for why).

    Propagates `QuarantineError` (app/security/quarantine.py) rather than
    swallowing it -- a caller must never treat a failed quarantine call
    as "text is clean," since that would let hidden instructions and
    unmasked personal data both reach an AI call unchecked.
    """
    quarantined = await quarantine.quarantine_text(raw_text)
    masked = pii_safety.mask_pii(quarantined.sanitized)

    return CleanedCallText(
        cleaned_text=masked.masked_text,
        threats_detected=quarantined.threats_detected,
        pii_types_masked=masked.types_found,
    )
