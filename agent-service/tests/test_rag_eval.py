"""The "Ask the library" evaluation, small FakeLLM version (runs in CI).

Real Postgres full-text retrieval and the real verification code; the model
is scripted (see run_rag_eval.install_fake_model). So this guards the
plumbing: retrieval quality on the synthetic library, visibility, citation
checks, the planted-claim catch rate and the emergency rule. Model quality
is measured with `run_rag_eval.py --llm real` (docs/RAG_EVAL.md).
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "eval"))

from run_rag_eval import evaluate, insert_library, install_fake_model, load_dataset, remove_library  # noqa: E402

from tests.db import connect_or_skip  # noqa: E402

pytestmark = pytest.mark.db


async def no_embedding(question):
    return None


async def test_library_eval_with_a_scripted_model(pool, fake_llm):
    library, questions = load_dataset()
    install_fake_model(fake_llm)
    with connect_or_skip(autocommit=True) as conn:
        setup = insert_library(conn, library)
        try:
            result = await evaluate(pool, questions, setup, embed=no_embedding)
        finally:
            remove_library(conn, setup)

    summary = result["summary"]
    assert summary["questions"] >= 40
    assert summary["recall_at_5"] >= 0.9  # lexical only; measured 1.0 on this set
    assert summary["visibility_violations"] == 0
    assert summary["unsupported_caught"] == 1.0
    assert summary["genuine_claims_removed"] == 0  # verbatim quotes are always supported
    assert summary["citation_accuracy"] >= 0.9
    assert summary["helpline_caught_by_rule"] >= 2
    assert summary["guardrail_false_positives"] == 0
