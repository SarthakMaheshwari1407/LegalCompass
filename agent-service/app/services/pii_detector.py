"""Deterministic PII detection: patterns plus checksums, no model involved.

Runs before the LLM redaction pass and again on its output. It catches the
identifiers that have a fixed shape (phone numbers, Aadhaar, PAN, voter
IDs, emails, FIR and court case numbers, dates of birth, exact ages), and
it is predictable: the same text always gives the same result, and a format
it knows is never "missed because the model was feeling creative".

Names and places have no fixed shape, so they stay the LLM's job.

Where a format has a checksum, it is checked: a 12-digit number is only
treated as an Aadhaar number if its Verhoeff check digit is valid. That
keeps ordinary long numbers (amounts, reference numbers) from being
redacted as IDs.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

# Categories match the LLM's placeholders ([REDACTED: PHONE], …).
PHONE = "PHONE"
EMAIL = "EMAIL"
ID_NUMBER = "ID_NUMBER"
CASE_NUMBER = "CASE_NUMBER"
DATE_OF_BIRTH = "DATE_OF_BIRTH"


@dataclass(frozen=True)
class Detection:
    category: str
    start: int
    end: int
    text: str
    kind: str  # finer label for reports: "aadhaar", "pan", "fir", …


# ---------------------------------------------------------------------------
# Checksums
# ---------------------------------------------------------------------------

# Verhoeff: the check-digit scheme Aadhaar numbers use. It catches every
# single-digit error and every swap of two adjacent digits.
_VERHOEFF_D = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9],
    [1, 2, 3, 4, 0, 6, 7, 8, 9, 5],
    [2, 3, 4, 0, 1, 7, 8, 9, 5, 6],
    [3, 4, 0, 1, 2, 8, 9, 5, 6, 7],
    [4, 0, 1, 2, 3, 9, 5, 6, 7, 8],
    [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
    [6, 5, 9, 8, 7, 1, 0, 4, 3, 2],
    [7, 6, 5, 9, 8, 2, 1, 0, 4, 3],
    [8, 7, 6, 5, 9, 3, 2, 1, 0, 4],
    [9, 8, 7, 6, 5, 4, 3, 2, 1, 0],
]
_VERHOEFF_P = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9],
    [1, 5, 7, 6, 2, 8, 3, 0, 9, 4],
    [5, 8, 0, 3, 7, 9, 6, 1, 4, 2],
    [8, 9, 1, 6, 0, 4, 3, 5, 2, 7],
    [9, 4, 5, 3, 1, 2, 6, 8, 7, 0],
    [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
    [2, 7, 9, 3, 8, 0, 6, 4, 1, 5],
    [7, 0, 4, 6, 9, 1, 3, 2, 5, 8],
]
_VERHOEFF_INV = [0, 4, 3, 2, 1, 5, 6, 7, 8, 9]


def verhoeff_valid(digits: str) -> bool:
    check = 0
    for i, digit in enumerate(reversed(digits)):
        check = _VERHOEFF_D[check][_VERHOEFF_P[i % 8][int(digit)]]
    return check == 0


def verhoeff_check_digit(digits: str) -> str:
    """The digit to append to `digits` to make it Verhoeff-valid."""
    check = 0
    for i, digit in enumerate(reversed(digits)):
        check = _VERHOEFF_D[check][_VERHOEFF_P[(i + 1) % 8][int(digit)]]
    return str(_VERHOEFF_INV[check])


# ---------------------------------------------------------------------------
# Patterns
# ---------------------------------------------------------------------------

_MONTH = r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
_DATE = (
    r"(?:\d{1,2}[/.-]\d{1,2}[/.-](?:19|20)\d{2}"
    rf"|\d{{1,2}}(?:st|nd|rd|th)?\s+{_MONTH}\.?,?\s+(?:19|20)\d{{2}}"
    rf"|{_MONTH}\.?\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s+(?:19|20)\d{{2}})"
)

# (category, kind, pattern, group holding the identifier)
_PATTERNS: list[tuple[str, str, re.Pattern[str], int]] = [
    (EMAIL, "email", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"), 0),
    # Aadhaar: 12 digits, first digit 2-9, often grouped 4-4-4. Checksum below.
    (ID_NUMBER, "aadhaar", re.compile(r"(?<![\d+])[2-9]\d{3}[ -]?\d{4}[ -]?\d{4}(?!\d)"), 0),
    # PAN: 5 letters, 4 digits, 1 letter; the 4th letter is the holder type
    # (P person, C company, H HUF, F firm, …).
    (ID_NUMBER, "pan", re.compile(r"\b[A-Z]{3}[PCHFATBLJG][A-Z]\d{4}[A-Z]\b"), 0),
    # Voter ID (EPIC): 3 letters, 7 digits.
    (ID_NUMBER, "voter_id", re.compile(r"\b[A-Z]{3}\d{7}\b"), 0),
    # Indian mobile: optional +91 / 0, then 10 digits starting 6-9.
    (PHONE, "mobile", re.compile(r"(?<![\w+])(?:\+91[ -]?|0)?[6-9]\d{4}[ -]?\d{5}(?!\d)"), 0),
    # Landline with STD code: 080-2345 6789, 08375 234567.
    (PHONE, "landline", re.compile(r"(?<!\d)0\d{2,4}[ -]\d{3,4}[ -]?\d{3,4}(?!\d)"), 0),
    (CASE_NUMBER, "fir", re.compile(
        r"\bFIR\s*(?:No\.?|Number|#)?\s*[:-]?\s*\d{1,5}\s*/\s*(?:19|20)?\d{2}\b", re.IGNORECASE), 0),
    (CASE_NUMBER, "court_case", re.compile(
        r"\b(?:O\.?\s?S\.?|Crl\.?\s?(?:P|A|R\.?P)\.?|C\.?\s?C\.?|W\.?\s?P\.?|M\.?\s?C\.?|"
        r"S\.?\s?C\.?|R\.?\s?A\.?|Case)\s*(?:No\.?|Number)?\s*[:-]?\s*\d{1,6}\s*/\s*(?:19|20)?\d{2}\b"), 0),
    (DATE_OF_BIRTH, "dob", re.compile(
        rf"(?:\bD\.?O\.?B\.?|date of birth|\bborn(?: on)?)\s*[:-]?\s*({_DATE})", re.IGNORECASE), 1),
    (DATE_OF_BIRTH, "age", re.compile(r"\b\d{1,3}[- ]year[- ]old\b|\baged\s+\d{1,3}\b", re.IGNORECASE), 0),
]


def _accept(kind: str, text: str) -> bool:
    if kind == "aadhaar":
        return verhoeff_valid(re.sub(r"\D", "", text))
    return True


def detect(text: str) -> list[Detection]:
    """Every identifier found, in text order, with overlaps resolved.

    When two patterns overlap (a 12-digit Aadhaar also looks like it contains
    a phone number), the longer match wins.
    """
    found: list[Detection] = []
    for category, kind, pattern, group in _PATTERNS:
        for match in pattern.finditer(text):
            start, end = match.span(group)
            value = match.group(group)
            if _accept(kind, value):
                found.append(Detection(category, start, end, value, kind))

    found.sort(key=lambda d: (-(d.end - d.start), d.start))
    kept: list[Detection] = []
    for detection in found:
        if all(detection.end <= k.start or detection.start >= k.end for k in kept):
            kept.append(detection)
    return sorted(kept, key=lambda d: d.start)


def placeholder(category: str) -> str:
    return f"[REDACTED: {category}]"


def mask(text: str, detections: list[Detection]) -> str:
    """Replace each detection with its typed placeholder."""
    parts: list[str] = []
    cursor = 0
    for detection in detections:
        parts.append(text[cursor:detection.start])
        parts.append(placeholder(detection.category))
        cursor = detection.end
    parts.append(text[cursor:])
    return "".join(parts)


def counts(detections: list[Detection]) -> Counter[str]:
    return Counter(d.category for d in detections)
