"""Canned answers that make the public demo usable without a real model.

FakeLLM's default placeholders are fine for tests, but some features turn
them into an empty or puzzling page: Similar Cases keeps only the
candidates the model scored, and the placeholder scores none. In demo mode
the fake scores every candidate in retrieval order, and every text answer
says plainly that no AI model was involved.
"""

from __future__ import annotations

import re

from app.clients.fake_llm import FakeLLM
from app.schemas.response_schemas import SimilarCasesRanking

DEMO_NOTE = "Demo mode: no AI model was called. Listed in search order, not judged for fit."
DEMO_TEXT = (
    "Demo mode: this is a placeholder, not an AI answer. The public demo never "
    "calls a model; a private deployment answers here with Gemini."
)
_POST_ID = re.compile(r"^post_id: (\S+)$", re.MULTILINE)


def rank_in_retrieval_order(user_prompt: str) -> SimilarCasesRanking:
    post_ids = list(dict.fromkeys(_POST_ID.findall(user_prompt)))
    return SimilarCasesRanking(
        rankings=[
            {"post_id": post_id, "relevance": max(90 - 5 * i, 10), "why_relevant": DEMO_NOTE}
            for i, post_id in enumerate(post_ids)
        ]
    )


def install_demo_responses(fake: FakeLLM) -> None:
    fake.respond_with(SimilarCasesRanking, rank_in_retrieval_order)
    fake.respond_with_text(lambda _prompt: DEMO_TEXT)
