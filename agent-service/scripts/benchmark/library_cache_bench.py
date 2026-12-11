"""Benchmark the "Ask the library" semantic cache.

    cd agent-service
    .venv/Scripts/python scripts/benchmark/library_cache_bench.py

Real: Postgres (library + cache tables), the embedding model (Gemini
embeddings, so GEMINI_API_KEY must be in agent-service/.env), the whole
answer_events flow and the cache code. Simulated: answer generation and
verification (FakeLLM with --latency-ms per call, default 2000), so this
spends embedding calls only.

As a signed-in reader, over the RAG eval library (19 topics, two questions
each, plus a paraphrase of the first one):
  A  first question of each topic        -> misses; answers are cached
  B  a paraphrase of each A question     -> should HIT (same question, new words)
  C  the second question of each topic   -> should MISS: same insight, different
                                            question; a hit would serve a wrong answer
  D  the A questions again, verbatim     -> should HIT

Also a threshold sweep over the same embeddings: for each similarity
threshold, how many B questions would hit (good) and how many C questions
would hit (false hits).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

# Fake generation, real embeddings: keep the Gemini key, nothing else from .env.
_env = Path(__file__).resolve().parents[2] / ".env"
for _line in _env.read_text(encoding="utf-8").splitlines() if _env.exists() else []:
    if _line.startswith("GEMINI_API_KEY="):
        os.environ["GEMINI_API_KEY"] = _line.split("=", 1)[1].strip()
os.environ["APP_ENV"] = "test"
os.environ["AI_PROVIDER"] = "fake"
os.environ.setdefault("DATABASE_URL", "postgresql://postgres:postgres@127.0.0.1:54322/postgres")

import argparse  # noqa: E402
import asyncio  # noqa: E402
import json  # noqa: E402
import math  # noqa: E402
import statistics  # noqa: E402
import time  # noqa: E402

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE.parent / "eval"))

import psycopg  # noqa: E402

from app.clients.fake_llm import FakeLLMConfig, reset_fake_llm  # noqa: E402
from app.config import settings  # noqa: E402
from app.services.access import Requester  # noqa: E402
from app.services.embeddings import embed_query  # noqa: E402
from app.services.library_answer import answer_events  # noqa: E402
from app.services.library_cache import PostgresAnswerCache  # noqa: E402
from app.services.library_search import PostgresRetriever  # noqa: E402
from run_rag_eval import embed_library, insert_library, install_fake_model, load_dataset, remove_library  # noqa: E402

RESULTS = HERE / "results" / "library_cache_bench.json"
THRESHOLDS = [0.85, 0.90, 0.92, 0.94, 0.95, 0.96, 0.98]


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    return dot / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))


async def main(latency_ms: int) -> dict:
    if not settings.gemini_api_key:
        raise SystemExit("GEMINI_API_KEY is needed for real embeddings (agent-service/.env).")
    from app.worker.db import create_pool

    library, questions = load_dataset()
    by_id = {q["id"]: q["question"] for q in questions}
    paraphrases = json.loads((HERE.parent / "eval" / "rag_dataset" / "paraphrases.json").read_text(encoding="utf-8"))
    firsts = [p["of"] for p in paraphrases]
    seconds = [f"q{int(q[1:]) + 1:02d}" for q in firsts]
    phases = {
        "A first questions": [by_id[q] for q in firsts],
        "B paraphrases": [p["question"] for p in paraphrases],
        "C same topic, different question": [by_id[q] for q in seconds],
        "D exact repeats": [by_id[q] for q in firsts],
    }

    embeddings: dict[str, list[float]] = {}

    async def embed(question: str) -> list[float] | None:
        if question not in embeddings:
            embeddings[question] = await embed_query(question)
        return embeddings[question]

    fake = reset_fake_llm(FakeLLMConfig(latency_seconds=latency_ms / 1000))
    install_fake_model(fake)

    with psycopg.connect(settings.database_url, autocommit=True) as conn:
        setup = insert_library(conn, library)
        try:
            await embed_library(conn, library, setup["key_to_id"])
            reader = Requester(id=str(setup["reader_id"]), role="individual")
            async with create_pool(settings.database_url, max_size=4) as pool:
                retriever, cache = PostgresRetriever(pool), PostgresAnswerCache(pool)
                phase_results = {}
                for name, asked in phases.items():
                    rows = []
                    for question in asked:
                        await embed(question)  # embedding time isn't what we're timing
                        calls_before = len(fake.calls)
                        started = time.perf_counter()
                        events = [e async for e in answer_events(question, reader, retriever, embed=embed, cache=cache)]
                        rows.append({
                            "question": question,
                            "hit": bool(events[-1].get("cached")),
                            "kind": events[-1]["kind"],
                            "seconds": round(time.perf_counter() - started, 3),
                            "model_calls": len(fake.calls) - calls_before,
                        })
                    phase_results[name] = {
                        "questions": len(rows),
                        "hit_rate": round(sum(r["hit"] for r in rows) / len(rows), 3),
                        "median_seconds": round(statistics.median(r["seconds"] for r in rows), 3),
                        "model_calls": sum(r["model_calls"] for r in rows),
                        "rows": rows,
                    }
        finally:
            conn.execute("delete from library_answer_cache where cited_post_ids && %s::uuid[]",
                         [list(setup["key_to_id"].values())])
            remove_library(conn, setup)

    # Threshold sweep: best similarity of each B / C question to the cached A questions.
    cached = [embeddings[q] for q in phases["A first questions"]]

    def best(question: str) -> tuple[float, int]:
        sims = [cosine(embeddings[question], c) for c in cached]
        return max(sims), sims.index(max(sims))

    b_best = [best(q) for q in phases["B paraphrases"]]
    c_best = [best(q) for q in phases["C same topic, different question"]]
    sweep = []
    for t in THRESHOLDS:
        sweep.append({
            "threshold": t,
            "paraphrase_hits": sum(1 for (s, i), n in zip(b_best, range(len(b_best)), strict=True) if s >= t and i == n),
            "paraphrases": len(b_best),
            "false_hits_same_topic": sum(1 for s, _ in c_best if s >= t),
            "same_topic_questions": len(c_best),
        })

    return {
        "embedding_model": settings.embedding_model,
        "configured_threshold": settings.library_cache_similarity,
        "simulated_llm_latency_ms": latency_ms,
        "phases": phase_results,
        "threshold_sweep": sweep,
        "similarity": {
            "paraphrase_to_original": [round(s, 3) for s, _ in b_best],
            "same_topic_other_question": [round(s, 3) for s, _ in c_best],
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Ask-the-library cache benchmark.")
    parser.add_argument("--latency-ms", type=int, default=2000)
    args = parser.parse_args()
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    result = asyncio.run(main(args.latency_ms))
    for name, phase in result["phases"].items():
        print(f"  {name:36} hit rate {phase['hit_rate']:.0%}  median {phase['median_seconds']}s  "
              f"model calls {phase['model_calls']}")
    print("\n  threshold  paraphrase hits  false hits (same topic, different question)")
    for row in result["threshold_sweep"]:
        print(f"  {row['threshold']:.2f}       {row['paraphrase_hits']}/{row['paraphrases']}"
              f"              {row['false_hits_same_topic']}/{row['same_topic_questions']}")
    RESULTS.parent.mkdir(parents=True, exist_ok=True)
    RESULTS.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"\nWrote {RESULTS}")
