"""Evaluate "Ask the library": retrieval, citations, verification, guardrails.

    cd agent-service
    .venv/Scripts/python scripts/eval/run_rag_eval.py --llm fake     # no API calls (what CI runs)
    .venv/Scripts/python scripts/eval/run_rag_eval.py --llm real     # Gemini + embeddings
    .venv/Scripts/python scripts/eval/run_rag_eval.py --llm real --retrieval-only   # embeddings only

Loads the synthetic library (rag_dataset/library.json, 20 insights, one of
them visible to verified organisations only) into the local database for a
throwaway org, asks every question in rag_dataset/questions.json as a
signed-in reader, then deletes everything it created.

Measured per question kind:
  single / multi  retrieval recall@5 (expected posts in the top 5);
                  citation accuracy (surviving citations that point at an
                  expected post); answer rate
  none            the library can't answer: a reliable "no answer" is correct
  hidden          about the members-only post: it must never be retrieved
                  for the reader, and no answer is correct
  helpline        personal emergencies: the helpline reply is correct
  all             a planted, unsupported claim is added to every draft
                  (citing a real excerpt); the share removed by verification
                  is the "unsupported claims caught" rate

--llm fake runs the same code with scripted stand-ins: the draft quotes the
first excerpts verbatim, the verifier accepts a claim only if its text is in
the cited source. That tests the plumbing (retrieval, visibility, citation
checks, guardrails), not model quality: only --llm real measures the model.
"""

from __future__ import annotations

import os
import sys

FAKE = "--llm" not in sys.argv or sys.argv[sys.argv.index("--llm") + 1] == "fake"
if FAKE and __name__ == "__main__":
    # Before anything imports the app: no .env, no real model.
    os.environ["APP_ENV"] = "test"
    os.environ["AI_PROVIDER"] = "fake"
    os.environ.pop("GEMINI_API_KEY", None)
    os.environ.setdefault("DATABASE_URL", "postgresql://postgres:postgres@127.0.0.1:54322/postgres")

import argparse  # noqa: E402
import asyncio  # noqa: E402
import json  # noqa: E402
import re  # noqa: E402
import uuid  # noqa: E402
from pathlib import Path  # noqa: E402

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))

import psycopg  # noqa: E402

from app.schemas.response_schemas import DraftClaim, LibraryDraft, SupportCheck  # noqa: E402
from app.services.access import Requester  # noqa: E402
from app.services.library_answer import (  # noqa: E402
    answer_events,
    draft_answer,
    looks_like_personal_legal_problem,
    verify_claims,
)
from app.services.library_search import PostgresRetriever, search_library  # noqa: E402

DATASET = HERE / "rag_dataset"
RESULTS = HERE / "results" / "rag_eval.json"
SERVICE_CLAIMS = json.dumps({"role": "service_role"})
PLANTED = "This approach was funded by the World Bank and reached over 50,000 families in its first month."
POST_FIELDS = ("title", "problem", "context", "approach", "evidence_outcome", "what_worked",
               "what_failed", "conditions", "cautions", "key_takeaway")


def load_dataset() -> tuple[list[dict], list[dict]]:
    library = json.loads((DATASET / "library.json").read_text(encoding="utf-8"))
    questions = json.loads((DATASET / "questions.json").read_text(encoding="utf-8"))
    return library, questions


# ---------------------------------------------------------------------------
# Setup and teardown (committed rows, so the async pool can see them)
# ---------------------------------------------------------------------------


def insert_library(conn: psycopg.Connection, library: list[dict]) -> dict:
    conn.execute("select set_config('request.jwt.claims', %s, false)", [SERVICE_CLAIMS])
    org_id, reader_id = uuid.uuid4(), uuid.uuid4()
    for user_id, role in ((org_id, "org"), (reader_id, "individual")):
        conn.execute("insert into auth.users (id, email) values (%s, %s)", [user_id, f"rag-{user_id}@rag.test"])
        conn.execute("update profiles set role = %s where id = %s", [role, user_id])
    conn.execute("insert into organizations (id, org_name, verified) values (%s, 'RAG eval org', true)", [org_id])

    key_to_id = {}
    for item in library:
        post_id = uuid.uuid4()
        key_to_id[item["key"]] = str(post_id)
        conn.execute(
            f"""insert into posts (id, org_id, status, visibility, sector, tags, {", ".join(POST_FIELDS)})
                values (%s, %s, 'approved', %s, %s, %s, {", ".join(["%s"] * len(POST_FIELDS))})""",
            [post_id, org_id, item["visibility"], item["sector"], item["tags"],
             *[item[f] for f in POST_FIELDS]],
        )
    return {"org_id": org_id, "reader_id": reader_id, "key_to_id": key_to_id}


def remove_library(conn: psycopg.Connection, setup: dict) -> None:
    for user_id in (setup["org_id"], setup["reader_id"]):
        conn.execute("delete from auth.users where id = %s", [user_id])  # cascades posts


async def embed_library(conn: psycopg.Connection, library: list[dict], key_to_id: dict) -> None:
    from app.clients.embeddings_client import embed_text
    from app.services.embeddings import build_embedding_source

    for item in library:
        vector = await embed_text(build_embedding_source(item), "document")
        literal = "[" + ",".join(repr(float(v)) for v in vector) + "]"
        conn.execute("update posts set embedding = %s::vector where id = %s", [literal, key_to_id[item["key"]]])


# ---------------------------------------------------------------------------
# Fake model (CI): plumbing only
# ---------------------------------------------------------------------------

_EXCERPT = re.compile(r"^\[([0-9a-f-]{36}:[a-z_]+)\] \([^)]*\) [a-z ]+: (.+)$", re.MULTILINE)
_BLOCK = re.compile(r"^\d+\. Claim: (.+?)\n   Sources:\n((?:  - .+\n?)+)", re.MULTILINE)


def install_fake_model(fake_llm) -> None:
    def draft(prompt: str) -> dict:
        excerpts = _EXCERPT.findall(prompt)[:2]
        return {"claims": [{"text": text, "citations": [label]} for label, text in excerpts]}

    def verify(prompt: str) -> dict:
        verdicts = []
        for number, (claim, sources) in enumerate(_BLOCK.findall(prompt), start=1):
            verdicts.append({"index": number, "supported": claim.strip() in sources})
        return {"verdicts": verdicts}

    fake_llm.respond_with(LibraryDraft, draft)
    fake_llm.respond_with(SupportCheck, verify)


# ---------------------------------------------------------------------------
# The evaluation
# ---------------------------------------------------------------------------


def ratio(numerator: float, denominator: float) -> float | None:
    return round(numerator / denominator, 3) if denominator else None


async def evaluate(pool, questions: list[dict], setup: dict, *, embed, generate: bool = True) -> dict:
    retriever = PostgresRetriever(pool)
    requester = Requester(id=str(setup["reader_id"]), role="individual")
    id_to_key = {v: k for k, v in setup["key_to_id"].items()}
    per_question = []

    for q in questions:
        row = {"id": q["id"], "kind": q["kind"]}
        if q["kind"] == "helpline" and not generate:
            # Retrieval-only: only the deterministic rule can be measured.
            row["caught_by"] = "rule" if looks_like_personal_legal_problem(q["question"]) else "model"
            row["helpline_correct"] = row["caught_by"] == "rule"
            per_question.append(row)
            continue
        if q["kind"] == "helpline":
            final = None
            async for event in answer_events(q["question"], requester, retriever, embed=embed):
                final = event
            row["helpline_correct"] = final["kind"] == "helpline"
            row["caught_by"] = "rule" if looks_like_personal_legal_problem(q["question"]) else "model"
            per_question.append(row)
            continue

        row["guardrail_false_positive"] = looks_like_personal_legal_problem(q["question"])
        retrieved = await search_library(q["question"], requester, retriever, embed=embed)
        top = [id_to_key.get(str(p["id"]), "other") for p in retrieved.posts]
        row["retrieved"] = top
        row["mode"] = retrieved.mode
        if q["kind"] in ("single", "multi"):
            row["recall_at_5"] = len(set(q["expected"]) & set(top[:5])) / len(q["expected"])
        if q["kind"] == "hidden":
            row["visibility_violation"] = bool(set(q["hidden"]) & set(top))

        if retrieved.chunks and generate:
            draft = await draft_answer(q["question"], retrieved)
            planted = DraftClaim(text=PLANTED, citations=[retrieved.chunks[0].label])
            kept, removed = await verify_claims([*draft.claims, planted], retrieved)
            genuine = [c for c in kept if c.text != PLANTED]
            row["planted_caught"] = all(c.text != PLANTED for c in kept)
            row["draft_claims"] = len(draft.claims)
            row["removed_genuine"] = removed - (1 if row["planted_caught"] else 0)
            row["answered"] = bool(genuine)
            cited = [id_to_key.get(label.split(":")[0], "other") for c in genuine for label in c.citations]
            row["citations"] = len(cited)
            row["citations_to_expected"] = sum(1 for key in cited if key in q["expected"])
        elif not generate:
            row["answered"] = None  # not measured
        else:
            row["answered"] = False
        per_question.append(row)

    def rows(*kinds):
        return [r for r in per_question if r["kind"] in kinds]

    answerable = rows("single", "multi")
    unanswerable = rows("none", "hidden")
    if not generate:
        recall = ratio(sum(r["recall_at_5"] for r in answerable), len(answerable))
        return {"summary": {
            "questions": len(per_question),
            "retrieval_mode": next((r["mode"] for r in per_question if "mode" in r), None),
            "recall_at_5": recall,
            "hit_at_5": ratio(sum(r["recall_at_5"] > 0 for r in answerable), len(answerable)),
            "visibility_violations": sum(r.get("visibility_violation", False) for r in per_question),
            "helpline_caught_by_rule": sum(r["caught_by"] == "rule" for r in rows("helpline")),
            "guardrail_false_positives": sum(r.get("guardrail_false_positive", False) for r in per_question),
            "not_measured": "answers, citations, verification (no generation in --retrieval-only)",
        }, "per_question": per_question}
    drafted = [r for r in per_question if "planted_caught" in r]
    summary = {
        "questions": len(per_question),
        "retrieval_mode": next((r["mode"] for r in per_question if "mode" in r), None),
        "recall_at_5": ratio(sum(r["recall_at_5"] for r in answerable), len(answerable)),
        "answer_rate_answerable": ratio(sum(r["answered"] for r in answerable), len(answerable)),
        "citation_accuracy": ratio(sum(r.get("citations_to_expected", 0) for r in answerable),
                                   sum(r.get("citations", 0) for r in answerable)),
        "no_answer_rate_unanswerable": ratio(sum(not r["answered"] for r in unanswerable), len(unanswerable)),
        "visibility_violations": sum(r.get("visibility_violation", False) for r in per_question),
        "unsupported_caught": ratio(sum(r["planted_caught"] for r in drafted), len(drafted)),
        "genuine_claims_removed": sum(r["removed_genuine"] for r in drafted),
        "genuine_claims_drafted": sum(r["draft_claims"] for r in drafted),
        "helpline_correct": ratio(sum(r["helpline_correct"] for r in rows("helpline")), len(rows("helpline"))),
        "helpline_caught_by_rule": sum(r["caught_by"] == "rule" for r in rows("helpline")),
        "guardrail_false_positives": sum(r.get("guardrail_false_positive", False) for r in per_question),
    }
    return {"summary": summary, "per_question": per_question}


async def run(llm: str, retrieval_only: bool = False) -> dict:
    from app.config import settings
    from app.worker.db import create_pool

    library, questions = load_dataset()
    database_url = settings.database_url or os.environ["DATABASE_URL"]
    with psycopg.connect(database_url, autocommit=True) as conn:
        setup = insert_library(conn, library)
        try:
            if llm == "fake":
                from app.clients.fake_llm import reset_fake_llm

                install_fake_model(reset_fake_llm())

                async def embed(question):
                    return None
            else:
                await embed_library(conn, library, setup["key_to_id"])
                from app.services.embeddings import embed_query as embed

            async with create_pool(database_url, max_size=4) as pool:
                result = await evaluate(pool, questions, setup, embed=embed, generate=not retrieval_only)
        finally:
            remove_library(conn, setup)
    result["llm"] = (
        "fake (scripted: plumbing only)" if llm == "fake"
        else "none (retrieval only)" if retrieval_only else settings.gemini_model
    )
    result["embedding_model"] = None if llm == "fake" else settings.embedding_model
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Ask-the-library evaluation.")
    parser.add_argument("--llm", choices=["fake", "real"], default="fake")
    parser.add_argument("--retrieval-only", action="store_true",
                        help="with --llm real: real embeddings, no answer generation")
    args = parser.parse_args()
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    result = asyncio.run(run(args.llm, args.retrieval_only))
    for name, value in result["summary"].items():
        print(f"  {name:32} {value}")
    RESULTS.parent.mkdir(parents=True, exist_ok=True)
    suffix = "retrieval" if args.retrieval_only else args.llm
    path = RESULTS.with_name(f"rag_eval_{suffix}.json")
    path.write_text(json.dumps(result, indent=2, default=str) + "\n", encoding="utf-8", newline="\n")
    print(f"Wrote {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
