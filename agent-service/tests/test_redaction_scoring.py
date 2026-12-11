"""The evaluation scorer: every reported redaction number depends on it."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "eval"))

from redaction_scoring import redacted_regions, score_note, summary  # noqa: E402

ORIGINAL = "Ramesh (98450 12345) met the PLV at the Haveri DLSA on 4 March 2025."


def labels(original: str = ORIGINAL) -> dict:
    def span(text: str, **extra) -> dict:
        start = original.index(text)
        return {"start": start, "end": start + len(text), "text": text, **extra}

    return {
        "spans": [span("Ramesh", category="PERSON"), span("98450 12345", category="PHONE")],
        "negatives": [span("the PLV", kind="role"), span("Haveri DLSA", kind="institution"),
                      span("4 March 2025", kind="event_date")],
    }


def test_regions_follow_placeholders_through_punctuation():
    redacted = "[REDACTED: PERSON] ([REDACTED: PHONE]) met the PLV at the Haveri DLSA on 4 March 2025."

    regions = redacted_regions(ORIGINAL, redacted)

    assert [(ORIGINAL[r.start:r.end], set(r.categories)) for r in regions] == [
        ("Ramesh (98450 12345)", {"PERSON", "PHONE"}),
    ]


def test_perfect_redaction():
    redacted = "[REDACTED: PERSON] ([REDACTED: PHONE]) met the PLV at the Haveri DLSA on 4 March 2025."

    result = summary(score_note(ORIGINAL, redacted, labels()))

    assert result["overall"]["recall_strict"] == 1.0
    assert result["overall"]["precision_regions_on_pii"] == 1.0
    assert result["overall"]["over_redaction_rate"] == 0.0
    assert result["per_category"]["PHONE"]["f1"] == 1.0


def test_a_leak_and_a_wrong_category():
    # The phone survives; the name is redacted but labelled as a location.
    redacted = "[REDACTED: LOCATION] (98450 12345) met the PLV at the Haveri DLSA on 4 March 2025."

    score = score_note(ORIGINAL, redacted, labels(), "n1")
    result = summary(score)

    assert [leak["text"] for leak in score.leaks] == ["98450 12345"]
    assert result["per_category"]["PHONE"]["recall"] == 0.0
    assert result["per_category"]["PERSON"]["recall"] == 0.0  # wrong category
    assert result["per_category"]["PERSON"]["recall_any_placeholder"] == 1.0  # but not leaked
    assert result["overall"]["recall_any_placeholder"] == 0.5


def test_over_redaction_of_negatives():
    redacted = (
        "[REDACTED: PERSON] ([REDACTED: PHONE]) met the PLV at the [REDACTED: LOCATION] DLSA "
        "on [REDACTED: DATE_OF_BIRTH]."
    )

    score = score_note(ORIGINAL, redacted, labels())
    result = summary(score)

    assert sorted(n["kind"] for n in score.over_redacted) == ["event_date", "institution"]
    assert result["overall"]["over_redaction_rate"] == pytest.approx(2 / 3)
    assert result["overall"]["precision_regions_on_pii"] == pytest.approx(1 / 3)


def test_rewording_without_placeholders_is_not_counted_as_redaction():
    redacted = "[REDACTED: PERSON] ([REDACTED: PHONE]) met the paralegal at the Haveri DLSA on 4 March 2025."

    assert summary(score_note(ORIGINAL, redacted, labels()))["overall"]["over_redaction_rate"] == 0.0


def test_deleted_text_counts_as_removed():
    redacted = "met the PLV at the Haveri DLSA on 4 March 2025."

    result = summary(score_note(ORIGINAL, redacted, labels()))

    assert result["overall"]["recall_any_placeholder"] == 1.0  # nothing leaked
    assert result["overall"]["recall_strict"] == 0.0  # but nothing was labelled either
