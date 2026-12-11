"""Redaction: how documents are chunked, and how chunk verdicts combine.

The model is FakeLLM, scripted per chunk, so these tests pin down the
service's own decisions: a document only clears automatically when it is
short enough AND every chunk is at most "low" risk.
"""

from __future__ import annotations

import dataclasses
import re

import pytest

from app.clients.fake_llm import FakeLLMError
from app.schemas.response_schemas import RedactionChunkResult
from app.services import redaction
from app.services.redaction import chunk_text, redact_document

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
# redact_document — risk aggregation
# ---------------------------------------------------------------------------

CHUNK_RE = re.compile(r"Chunk (\d+) of (\d+)")


@pytest.fixture
def small_chunks(monkeypatch):
    """Chunk every ~50 characters and auto-clear at most `max_chunks` chunks."""

    def apply(max_chunks: int = 3) -> None:
        patched = dataclasses.replace(
            redaction.settings, redaction_chunk_chars=50, redaction_max_auto_chunks=max_chunks
        )
        monkeypatch.setattr(redaction, "settings", patched)

    return apply


def document(chunk_count: int) -> str:
    """`chunk_count` paragraphs that each fill one 50-character chunk."""
    return "\n\n".join(f"Paragraph {i} " + "z" * 30 for i in range(1, chunk_count + 1))


def script_chunks(fake_llm, per_chunk: dict[int, dict]) -> None:
    """Answer chunk N with per_chunk[N] (default: clean, risk none)."""

    def respond(prompt: str) -> dict:
        index = int(CHUNK_RE.search(prompt).group(1))
        answer = {"redacted_text": f"redacted {index}", "residual_risk": "none"}
        answer.update(per_chunk.get(index, {}))
        return answer

    fake_llm.respond_with(RedactionChunkResult, respond)


async def test_every_chunk_low_risk_clears(fake_llm, small_chunks):
    small_chunks()
    script_chunks(fake_llm, {1: {"residual_risk": "low"}, 2: {"residual_risk": "none"}})

    result = await redact_document(document(2))

    assert result["chunk_count"] == 2
    assert result["redaction_status"] == "cleared"
    assert result["residual_risk"] == "low"
    assert result["reason"] is None


@pytest.mark.parametrize("risky", ["medium", "high"])
async def test_one_risky_chunk_sends_the_document_to_review(fake_llm, small_chunks, risky):
    small_chunks()
    script_chunks(
        fake_llm,
        {2: {"residual_risk": risky, "residual_note": "A unique job title remains."}},
    )

    result = await redact_document(document(3))

    assert result["redaction_status"] == "needs_manual_review"
    assert result["residual_risk"] == risky
    assert "A unique job title remains." in result["reason"]


async def test_worst_risk_wins_regardless_of_order(fake_llm, small_chunks):
    small_chunks()
    script_chunks(
        fake_llm,
        {1: {"residual_risk": "high"}, 2: {"residual_risk": "low"}, 3: {"residual_risk": "medium"}},
    )

    result = await redact_document(document(3))

    assert result["residual_risk"] == "high"


async def test_too_many_chunks_needs_review_even_when_clean(fake_llm, small_chunks):
    small_chunks(max_chunks=2)
    script_chunks(fake_llm, {})

    result = await redact_document(document(3))

    assert result["chunk_count"] == 3
    assert result["residual_risk"] == "none"
    assert result["redaction_status"] == "needs_manual_review"
    assert "3 chunks" in result["reason"]


async def test_findings_are_summed_across_chunks(fake_llm, small_chunks):
    small_chunks()
    script_chunks(
        fake_llm,
        {
            1: {"findings": [{"category": "PERSON", "count": 2, "note": "names"}]},
            2: {
                "findings": [
                    {"category": "PERSON", "count": 3, "note": "later note is ignored"},
                    {"category": "PHONE", "count": 1},
                ]
            },
        },
    )

    result = await redact_document(document(2))

    summary = [(f.category, f.count, f.note) for f in result["findings"]]
    assert summary == [("PERSON", 5, "names"), ("PHONE", 1, None)]


async def test_redacted_text_keeps_chunk_order(fake_llm, small_chunks):
    small_chunks()
    script_chunks(fake_llm, {})

    result = await redact_document(document(3))

    assert result["redacted_text"] == "redacted 1\n\nredacted 2\n\nredacted 3"
    assert len(fake_llm.calls) == 3


async def test_a_provider_error_is_not_swallowed(fake_llm, small_chunks):
    small_chunks()
    script_chunks(fake_llm, {})
    fake_llm.fail_next("429")

    with pytest.raises(FakeLLMError):
        await redact_document(document(2))
