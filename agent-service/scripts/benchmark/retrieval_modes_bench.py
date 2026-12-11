"""Lexical vs vector vs hybrid (RRF) retrieval quality on the RAG eval set.

    cd agent-service
    .venv/Scripts/python scripts/benchmark/retrieval_modes_bench.py

Real embeddings (Gemini, from agent-service/.env): about 83 embedding calls,
no generation. Loads the synthetic RAG eval library for a throwaway org and
asks, as a signed-in reader:
  * the 44 original questions (40 single-source, 4 two-source);
  * 19 paraphrases (most still share a key noun with their insight);
  * 12 hard paraphrases that avoid the insight's key terms entirely
    ("money for women whose husbands died", not "widow pensions").
Reports recall@5 and MRR (1 / rank of the first relevant insight) per mode.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE.parent / "eval"))

import psycopg  # noqa: E402

from app.config import settings  # noqa: E402
from app.services.access import Requester  # noqa: E402
from app.services.embeddings import embed_query  # noqa: E402
from app.services.library_search import PostgresRetriever, search_library  # noqa: E402
from run_rag_eval import embed_library, insert_library, load_dataset, remove_library  # noqa: E402

RESULTS = HERE / "results" / "retrieval_modes_bench.json"


class VectorOnly(PostgresRetriever):
    async def lexical(self, query, limit):
        return []


async def main() -> dict:
    if not settings.gemini_api_key or settings.embedding_provider != "gemini":
        raise SystemExit("Needs GEMINI_API_KEY and EMBEDDING_PROVIDER=gemini (real embeddings).")
    from app.worker.db import create_pool

    library, questions = load_dataset()
    dataset = HERE.parent / "eval" / "rag_dataset"
    paraphrases = json.loads((dataset / "paraphrases.json").read_text(encoding="utf-8"))
    hard = json.loads((dataset / "hard_paraphrases.json").read_text(encoding="utf-8"))
    by_id = {q["id"]: q for q in questions}
    sets = {
        "original questions": [(q["question"], q["expected"]) for q in questions if q["kind"] in ("single", "multi")],
        "paraphrases": [(p["question"], by_id[p["of"]]["expected"]) for p in paraphrases],
        "hard paraphrases (no shared key terms)": [(p["question"], by_id[p["of"]]["expected"]) for p in hard],
    }

    cache: dict[str, list[float]] = {}

    async def embed(question):
        if question not in cache:
            cache[question] = await embed_query(question)
        return cache[question]

    async def no_embed(question):
        return None

    results: dict = {}
    with psycopg.connect(settings.database_url, autocommit=True) as conn:
        setup = insert_library(conn, library)
        try:
            await embed_library(conn, library, setup["key_to_id"])
            id_to_key = {v: k for k, v in setup["key_to_id"].items()}
            reader = Requester(id=str(setup["reader_id"]), role="individual")
            async with create_pool(settings.database_url, max_size=4) as pool:
                modes = {
                    "lexical": (PostgresRetriever(pool), no_embed),
                    "vector": (VectorOnly(pool), embed),
                    "hybrid (RRF)": (PostgresRetriever(pool), embed),
                }
                for set_name, asked in sets.items():
                    for mode, (retriever, embedder) in modes.items():
                        recalls, reciprocal = [], []
                        for question, expected in asked:
                            found = await search_library(question, reader, retriever, embed=embedder)
                            keys = [id_to_key.get(str(p["id"]), "other") for p in found.posts]
                            recalls.append(len(set(expected) & set(keys[:5])) / len(expected))
                            rank = next((i for i, k in enumerate(keys, start=1) if k in expected), None)
                            reciprocal.append(1 / rank if rank else 0.0)
                        results.setdefault(set_name, {})[mode] = {
                            "questions": len(asked),
                            "recall_at_5": round(sum(recalls) / len(recalls), 3),
                            "mrr": round(sum(reciprocal) / len(reciprocal), 3),
                        }
        finally:
            remove_library(conn, setup)
    return {"embedding_model": settings.embedding_model, "results": results}


if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    out = asyncio.run(main())
    print("| question set | mode | recall@5 | MRR |\n|---|---|---|---|")
    for set_name, modes in out["results"].items():
        for mode, r in modes.items():
            print(f"| {set_name} ({r['questions']}) | {mode} | {r['recall_at_5']} | {r['mrr']} |")
    RESULTS.parent.mkdir(parents=True, exist_ok=True)
    RESULTS.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"\nWrote {RESULTS}")
