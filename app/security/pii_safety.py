"""SD-42: AI Kit Safety PII masking, adapted for this Python/FastAPI
backend.

The issue's "Code to reuse" note calls this one "Adapt": the real AI Kit
Safety package (`/Users/aideveloper/ai-kit/packages/safety/src/
PIIDetector.ts`, `@aikit/core/security`'s `PIIDetector`) is a genuine,
documented PII-detection-and-redaction library -- but it is TypeScript,
and this backend is Python/FastAPI. Per the gap analysis's general
caveat on TS-repo "reuse" (docs/gap-analysis.md's "Contradictions and
risks" section: "'Reuse' ... literally means porting logic ... not
copying TS files into a Python repo"), adapting it means porting its
built-in regex patterns into Python, not importing the package.

Patterns below are copied verbatim (as Python re patterns) from
PIIDetector.ts's `initializePatterns()` for the PII types a sales call
transcript plausibly contains -- email, US/Canada phone, US SSN, and
credit card numbers. Nothing here is invented: every pattern's source
line in PIIDetector.ts is cited in BUILT_IN_PATTERNS below. Region-
specific variants (UK/EU/AU phone, IBAN, VAT, passports, etc.) and the
full custom-pattern/import-export framework in the original package are
out of scope for this story -- SD-42's acceptance criteria is "personal
data is masked before any AI call," not a full port of AI Kit Safety's
entire surface.

Masking strategy mirrors PIIDetector.ts's LABEL redaction strategy
(`[EMAIL]`, `[PHONE]`, ...) -- the default and clearest strategy for a
sales call transcript a human coach may later skim.
"""
from __future__ import annotations

import re
from typing import List, NamedTuple

from pydantic import BaseModel

# Patterns and confidence/format metadata copied from PIIDetector.ts
# (/Users/aideveloper/ai-kit/packages/safety/src/PIIDetector.ts):
#   EMAIL        -> line 70
#   PHONE (US)   -> line 82
#   SSN          -> line 129
#   CREDIT_CARD  -> line 141
# Evaluated in this fixed order (most specific/sensitive first, same
# intent as PatternPriority.CRITICAL-before-MEDIUM in the original) so a
# digit run that could match more than one pattern is attributed to the
# first rule it hits, never double-masked.
BUILT_IN_PATTERNS: List[tuple[str, re.Pattern]] = [
    ("SSN", re.compile(r"\b(?!000|666|9\d{2})\d{3}[-\s]?(?!00)\d{2}[-\s]?(?!0000)\d{4}\b")),
    (
        "CREDIT_CARD",
        re.compile(
            r"\b(?:4[0-9]{12}(?:[0-9]{3})?|5[1-5][0-9]{14}|3[47][0-9]{13}"
            r"|3(?:0[0-5]|[68][0-9])[0-9]{11}|6(?:011|5[0-9]{2})[0-9]{12}"
            r"|(?:2131|1800|35\d{3})\d{11})\b"
        ),
    ),
    ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    (
        "PHONE",
        re.compile(r"\b(?:\+?1[-.\s]?)?\(?([0-9]{3})\)?[-.\s]?([0-9]{3})[-.\s]?([0-9]{4})\b"),
    ),
]


class PIIMaskResult(BaseModel):
    """Result of masking personal data out of one piece of text."""

    masked_text: str
    types_found: List[str]


def mask_pii(text: str) -> PIIMaskResult:
    """Mask personal data in `text` before it is ever passed to an AI
    call (AC: "Personal data is masked by AI Kit Safety before any AI
    call").

    Uses PIIDetector.ts's LABEL redaction strategy: each match is
    replaced with `[TYPE]`. Deterministic regex matching only -- no
    model call, per DoD's "No AI arithmetic."
    """
    types_found: List[str] = []
    masked = text

    for pii_type, pattern in BUILT_IN_PATTERNS:
        if pattern.search(masked):
            types_found.append(pii_type)
            masked = pattern.sub(f"[{pii_type}]", masked)

    return PIIMaskResult(masked_text=masked, types_found=types_found)
