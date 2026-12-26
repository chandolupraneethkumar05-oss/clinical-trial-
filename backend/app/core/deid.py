"""
ProtocolShield Lightweight PHI De-Identification Utility (HIPAA Safe Harbor subset).

Redacts common direct patient identifiers before sending user-entered text or
document excerpts to external cloud LLM APIs (e.g., Google Gemini), while
preserving clinical protocol thresholds, lab values, stages, biomarkers, and
de-identified questions.

NOTE: Regex-based scrubbing reduces accidental PHI exposure but is NOT a
replacement for a signed BAA, institutional DLP, or ML-based NER (e.g., Presidio)
for regulated production PHI processing.
"""
from __future__ import annotations

import re
from typing import Tuple

_PHI_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    (
        "SSN",
        re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
        "[REDACTED_SSN]",
    ),
    (
        "EMAIL",
        re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
        "[REDACTED_EMAIL]",
    ),
    (
        "PHONE",
        re.compile(
            r"(?<!\d)(?:\+?1[-.\s]?)?(?:\(\d{3}\)|\d{3})[-.\s]\d{3}[-.\s]\d{4}(?!\d)"
        ),
        "[REDACTED_PHONE]",
    ),
    (
        "MRN",
        re.compile(
            r"\b(?:MRN|Medical\s+Record\s*(?:Number|No\.?|#)|Patient\s+ID|Subject\s+ID)"
            r"\s*[:#]?\s*[A-Z0-9-]{4,20}\b",
            re.IGNORECASE,
        ),
        "[REDACTED_ID]",
    ),
    (
        "DOB",
        re.compile(
            r"\b(?:DOB|Date\s+of\s+Birth|Birth\s*date)\s*[:#]?\s*"
            r"(?:\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}[/-]\d{1,2}[/-]\d{1,2}|[A-Za-z]{3,9}\s+\d{1,2},?\s+\d{4})\b",
            re.IGNORECASE,
        ),
        "[REDACTED_DOB]",
    ),
    (
        "PATIENT_NAME",
        re.compile(
            r"\b(?:Patient\s+Name|Subject\s+Name|Full\s+Name)\s*:\s*"
            r"[A-Z][a-z]+(?:\s+[A-Z][a-z.'-]+){1,2}\b"
        ),
        "Patient Name: [REDACTED_NAME]",
    ),
    (
        "IP_ADDRESS",
        re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"),
        "[REDACTED_IP]",
    ),
    (
        "STREET_ADDRESS",
        re.compile(
            r"\b\d{1,5}\s+(?:[A-Z][a-zA-Z0-9.'-]+\s+){1,4}"
            r"(?:Street|St|Avenue|Ave|Road|Rd|Boulevard|Blvd|Drive|Dr|Lane|Ln|Way|Court|Ct|Place|Pl)\b\.?",
        ),
        "[REDACTED_ADDRESS]",
    ),
]


def redact_phi_with_report(text: str) -> Tuple[str, list[str]]:
    """
    Scrubs common direct PHI identifiers from `text`.

    Returns `(redacted_text, matched_categories)` where `matched_categories`
    is a deduplicated sorted list of PHI rule names that matched.
    """
    if not text:
        return "", []

    redacted = text
    matched: set[str] = set()
    for category, pattern, replacement in _PHI_PATTERNS:
        new_text, count = pattern.subn(replacement, redacted)
        if count > 0:
            matched.add(category)
            redacted = new_text

    return redacted, sorted(matched)


def redact_phi(text: str) -> str:
    """Convenience wrapper returning only the scrubbed text."""
    redacted, _ = redact_phi_with_report(text)
    return redacted
