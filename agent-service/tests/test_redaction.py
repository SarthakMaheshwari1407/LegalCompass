"""Redaction: how documents are chunked, and how chunk verdicts combine.

These pin down the service's own decisions: a document only clears
automatically when it is short enough AND every chunk is at most "low" risk.
The LLM side (concurrency, checkpoints, retries) is covered by
tests/test_pipeline.py.
"""

from __future__ import annotations

import dataclasses

import pytest

from app.schemas.response_schemas import RedactionChunkResult
from app.services import redaction
from app.services.redaction import chunk_text, summarise

# ---------------------------------------------------------------------------
# chunk_text
# ---------------------------------------------------------------------------


def test_short_text_is_one_chunk_unchanged():
    text = "One paragraph.\n\nAnother paragraph."

    assert chunk_text(text, 1_000) == [text]


def test_splits_on_paragraph_boundaries():
    paragraphs = [f"Paragraph {i} " + "x" * 30 for i in range(6)]
    text = "\n\n".join(paragraphs)

    chunks = chunk_text(text, 100)

    assert len(chunks) > 1
    # No paragraph is cut in half: every chunk is a run of whole paragraphs.
    for chunk in chunks:
        assert all(part in paragraphs for part in chunk.split("\n\n"))
    assert "\n\n".join(chunks) == text


def test_no_chunk_is_longer_than_the_window():
    text = "\n\n".join("word " * n for n in range(1, 40))

    assert all(len(chunk) <= 120 for chunk in chunk_text(text, 120))


def test_an_oversized_paragraph_is_hard_split():
    text = "short intro\n\n" + "y" * 250 + "\n\nshort outro"

    chunks = chunk_text(text, 100)

    assert chunks[0] == "short intro"
    assert chunks[-1] == "short outro"
    assert "".join(chunks[1:-1]) == "y" * 250
    assert all(len(chunk) <= 100 for chunk in chunks)


def test_blank_paragraphs_never_become_empty_chunks():
    text = "a" * 60 + "\n\n\n\n\n\n" + "b" * 60

    chunks = chunk_text(text, 70)

    assert chunks == ["a" * 60, "b" * 60]


# ---------------------------------------------------------------------------
# summarise — how chunk verdicts combine (pure: no LLM involved)
# ---------------------------------------------------------------------------


@pytest.fixture
def max_auto_chunks(monkeypatch):
    def apply(limit: int) -> None:
        patched = dataclasses.replace(redaction.settings, redaction_max_auto_chunks=limit)
        monkeypatch.setattr(redaction, "settings", patched)

    return apply


def chunk(text: str = "redacted", risk: str = "none", note: str | None = None, findings=()):
    return RedactionChunkResult(
        redacted_text=text, residual_risk=risk, residual_note=note, findings=list(findings)
    )


def test_every_chunk_low_risk_clears():
    result = summarise([chunk(risk="low"), chunk(risk="none")])

    assert result["chunk_count"] == 2
    assert result["redaction_status"] == "cleared"
    assert result["residual_risk"] == "low"
    assert result["reason"] is None


@pytest.mark.parametrize("risky", ["medium", "high"])
def test_one_risky_chunk_sends_the_document_to_review(risky):
    result = summarise(
        [chunk(), chunk(risk=risky, note="A unique job title remains."), chunk()]
    )

    assert result["redaction_status"] == "needs_manual_review"
    assert result["residual_risk"] == risky
    assert "A unique job title remains." in result["reason"]


def test_worst_risk_wins_regardless_of_order():
    result = summarise([chunk(risk="high"), chunk(risk="low"), chunk(risk="medium")])

    assert result["residual_risk"] == "high"


def test_too_many_chunks_needs_review_even_when_clean(max_auto_chunks):
    max_auto_chunks(2)

    result = summarise([chunk(), chunk(), chunk()])

    assert result["residual_risk"] == "none"
    assert result["redaction_status"] == "needs_manual_review"
    assert "3 chunks" in result["reason"]


def test_findings_are_summed_across_chunks():
    result = summarise(
        [
            chunk(findings=[{"category": "PERSON", "count": 2, "note": "names"}]),
            chunk(
                findings=[
                    {"category": "PERSON", "count": 3, "note": "later note is ignored"},
                    {"category": "PHONE", "count": 1},
                ]
            ),
        ]
    )

    summary = [(f.category, f.count, f.note) for f in result["findings"]]
    assert summary == [("PERSON", 5, "names"), ("PHONE", 1, None)]


def test_redacted_text_keeps_chunk_order():
    result = summarise([chunk("one"), chunk("two"), chunk("three")])

    assert result["redacted_text"] == "one\n\ntwo\n\nthree"


# ---------------------------------------------------------------------------
# redact_chunk_hybrid — deterministic layer around the LLM (FakeLLM)
# ---------------------------------------------------------------------------

NOTE = "Ramesh (98450 12345, FIR No. 12/2025) met the PLV at the Haveri DLSA."


def echo(prompt: str) -> dict:
    """A 'model' that redacts nothing: returns the chunk it was sent."""
    body = prompt.split("<<<\n", 1)[1].rsplit("\n>>>", 1)[0]
    return {"redacted_text": body, "residual_risk": "none"}


async def test_the_model_never_sees_patterned_identifiers(fake_llm):
    fake_llm.respond_with(RedactionChunkResult, echo)

    await redaction.redact_chunk_hybrid(NOTE, 1, 1)

    sent = fake_llm.calls[0].user_prompt
    assert "98450 12345" not in sent and "12/2025" not in sent
    assert "[REDACTED: PHONE]" in sent and "[REDACTED: CASE_NUMBER]" in sent
    assert "Haveri DLSA" in sent  # institutions are left for the model to keep


async def test_findings_include_what_the_deterministic_layer_masked(fake_llm):
    fake_llm.respond_with(
        RedactionChunkResult,
        lambda prompt: {
            **echo(prompt),
            "findings": [{"category": "PERSON", "count": 1}, {"category": "PHONE", "count": 1}],
        },
    )

    result = await redaction.redact_chunk_hybrid(NOTE, 1, 1)

    counts = {f.category: f.count for f in result.findings}
    assert counts == {"PERSON": 1, "PHONE": 2, "CASE_NUMBER": 1}
    assert result.residual_risk == "none"


async def test_a_leak_in_the_model_output_is_masked_and_forces_review(fake_llm):
    # The model "restores" a phone number that was masked before it saw the text.
    fake_llm.respond_with(
        RedactionChunkResult,
        lambda prompt: {"redacted_text": "[REDACTED: PERSON] called 98450 12345.", "residual_risk": "none"},
    )

    result = await redaction.redact_chunk_hybrid(NOTE, 1, 1)

    assert result.redacted_text == "[REDACTED: PERSON] called [REDACTED: PHONE]."
    assert result.residual_risk == "high"
    assert "post-check found 1 identifier(s) (mobile)" in result.residual_note
    assert summarise([result])["redaction_status"] == "needs_manual_review"


async def test_escaped_line_breaks_from_the_model_are_restored(fake_llm):
    # Seen in 30 of 33 real answers during the eval: "\n" written as text.
    fake_llm.respond_with(
        RedactionChunkResult,
        lambda _: {"redacted_text": "First paragraph.\n\nSecond.", "residual_risk": "none"},
    )

    result = await redaction.redact_chunk("First paragraph.\n\nSecond.", 1, 1)

    assert result.redacted_text == "First paragraph.\n\nSecond."


def test_genuine_backslash_n_in_the_source_is_left_alone():
    source = r"The path C:\new\notes.txt was mentioned."

    assert redaction.restore_line_breaks(source, source) == source
