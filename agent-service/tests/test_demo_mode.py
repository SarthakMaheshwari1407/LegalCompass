"""Demo mode: a public demo must never call a paid model."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.clients.demo_responses import DEMO_NOTE, rank_in_retrieval_order
from app.clients.fake_llm import FakeLLM
from app.schemas.response_schemas import SimilarCasesRanking

SERVICE_ROOT = Path(__file__).resolve().parents[1]


def _providers_with(env: dict[str, str]) -> list[str]:
    """Settings are read once at import, so check them in a fresh interpreter."""
    code = "from app.config import settings; print(settings.ai_provider, settings.embedding_provider)"
    out = subprocess.run(
        [sys.executable, "-c", code],
        cwd=SERVICE_ROOT,
        env={**os.environ, "APP_ENV": "test", **env},
        capture_output=True,
        text=True,
        check=True,
    )
    return out.stdout.split()


@pytest.mark.parametrize(
    "env, provider, embeddings",
    [
        ({"DEMO_MODE": "true", "AI_PROVIDER": "gemini", "EMBEDDING_PROVIDER": "gemini"}, "fake", "hashing"),
        ({"DEMO_MODE": "true", "DEMO_ALLOW_REAL_AI": "true", "AI_PROVIDER": "gemini"}, "gemini", "gemini"),
        ({"DEMO_MODE": "false", "AI_PROVIDER": "gemini"}, "gemini", "gemini"),
    ],
)
def test_demo_mode_locks_the_providers(env, provider, embeddings):
    env = {"EMBEDDING_PROVIDER": "gemini", "DEMO_ALLOW_REAL_AI": "false", **env}
    assert _providers_with(env) == [provider, embeddings]


def test_demo_ranking_scores_every_candidate_in_order():
    prompt = "Candidate insights:\n\npost_id: a\ntitle: A\n\n---\n\npost_id: b\ntitle: B\n\npost_id: a"
    ranking = rank_in_retrieval_order(prompt)
    assert [r.post_id for r in ranking.rankings] == ["a", "b"]
    assert ranking.rankings[0].relevance > ranking.rankings[1].relevance
    assert all(r.why_relevant == DEMO_NOTE for r in ranking.rankings)


async def test_installed_demo_responses_answer_the_rerank():
    from app.clients.demo_responses import install_demo_responses

    fake = FakeLLM()
    install_demo_responses(fake)
    out = await fake.generate_structured(
        system_prompt="", user_prompt="post_id: x\n", output_model=SimilarCasesRanking, max_output_tokens=10
    )
    assert [r.post_id for r in out.rankings] == ["x"]
    text = await fake.generate_text(system_prompt="", user_prompt="q", max_output_tokens=10)
    assert text.startswith("Demo mode")
