"""Generate SYNTHETIC insights with local embeddings, for search benchmarks.

    cd agent-service
    .venv/Scripts/python scripts/benchmark/generate_insights.py              # 100,000 rows
    .venv/Scripts/python scripts/benchmark/generate_insights.py --count 5000

Writes table bench.insights in the LOCAL database (its own schema, so the
experiments never touch the app's tables). All text is generated from
templates: no real people, places of incidents or cases.

Embeddings: the local feature-hashing embedding (app/services/hashing_embedder.py),
NOT a paid API. 100,000 calls to Gemini would cost money and hit free-tier
limits for no benefit: index speed, size and recall against exact search
depend on vector dimensions and structure, not on whose model made them.
Retrieval quality is measured separately with the real model.
"""

from __future__ import annotations

import argparse
import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import psycopg  # noqa: E402

from app.services.embeddings import build_embedding_source  # noqa: E402
from app.services.hashing_embedder import _slot  # noqa: E402

DATABASE_URL = "postgresql://postgres:postgres@127.0.0.1:54322/postgres"

SECTORS = {
    "access to justice": ["legal aid applications", "free legal aid awareness", "paralegal coverage"],
    "social security": ["widow pensions", "old age pensions", "MGNREGA wages", "scholarship payments"],
    "labour": ["unpaid wages", "bonded labour", "migrant worker contracts", "construction worker welfare"],
    "gender": ["domestic violence", "maintenance claims", "dowry harassment", "protection orders"],
    "child rights": ["child marriage", "child labour", "school dropouts", "POCSO reporting"],
    "land": ["land records", "boundary disputes", "tenancy rights", "forest rights claims"],
    "courts": ["Lok Adalat settlements", "court summons", "case delays", "undertrial bail"],
    "identity": ["ration cards", "Aadhaar corrections", "caste certificates", "disability certificates"],
    "cybercrime": ["UPI fraud", "loan app harassment", "fake job offers online"],
    "consumer": ["defective goods", "insurance claim rejections", "electricity billing disputes"],
}
DISTRICTS = [
    "Bagalkot", "Ballari", "Belagavi", "Bengaluru Rural", "Bengaluru Urban", "Bidar", "Chamarajanagar",
    "Chikkaballapur", "Chikkamagaluru", "Chitradurga", "Dakshina Kannada", "Davanagere", "Dharwad",
    "Gadag", "Hassan", "Haveri", "Kalaburagi", "Kodagu", "Kolar", "Koppal", "Mandya", "Mysuru",
    "Raichur", "Ramanagara", "Shivamogga", "Tumakuru", "Udupi", "Uttara Kannada", "Vijayanagara",
    "Vijayapura", "Yadgir",
]
ACTORS = ["paralegal volunteers", "panel advocates", "the DLSA", "the taluk legal services committee",
          "community volunteers", "a women's collective", "law students", "the district administration"]
METHODS = ["held weekly camps", "set up a help desk", "ran door-to-door visits", "trained local volunteers",
           "worked with the tahsildar's office", "organised joint meetings with officials",
           "used phone follow-ups", "filed applications in batches", "mediated between the parties",
           "held sessions at self-help group meetings"]
OUTCOMES = ["applications doubled within six months", "most cases were resolved in under three months",
            "fewer people missed hearings", "arrears were paid to most families",
            "complaints were acted on faster", "settlements rose compared with the previous year",
            "only a few cases moved forward", "results were mixed across villages"]
LESSONS = ["go to people on a predictable day", "follow each case in person until it is closed",
           "involve the officials who make the decision", "keep copies of every application",
           "train volunteers who speak the local language", "explain the process before the hearing",
           "protect the identity of whoever reports", "start before the deadline, not after it"]


def make_insight(rng: random.Random, i: int) -> dict:
    sector = rng.choice(list(SECTORS))
    topic = rng.choice(SECTORS[sector])
    district = rng.choice(DISTRICTS)
    actor, method = rng.choice(ACTORS), rng.choice(METHODS)
    return {
        "id": i,
        "sector": sector,
        "district": district,
        "title": f"{actor.capitalize()} {method} on {topic} in {district}",
        "problem": f"People in {district} struggled with {topic} and rarely reached help in time.",
        "context": f"{rng.choice(['Rural', 'Peri-urban', 'Tribal', 'Urban'])} taluks of {district}, "
                   f"{rng.choice(['low literacy', 'long travel times', 'seasonal migration', 'distrust of officials'])}.",
        "approach": f"{actor.capitalize()} {method} focused on {topic}.",
        "evidence_outcome": f"{rng.choice(OUTCOMES).capitalize()}.",
        "key_takeaway": f"For {topic}, {rng.choice(LESSONS)}.",
    }


def vector_text(text: str) -> str:
    """pgvector text for the hashing embedding, built sparsely (most dims are 0)."""
    from app.services.hashing_embedder import _WORD, DIMENSIONS

    words = _WORD.findall(text.lower())
    features = words + [f"{a} {b}" for a, b in zip(words, words[1:], strict=False)]
    sums: dict[int, float] = {}
    for feature in features:
        index, sign = _slot(feature)
        sums[index] = sums.get(index, 0.0) + sign
    norm = sum(v * v for v in sums.values()) ** 0.5 or 1.0
    values = ["0"] * DIMENSIONS
    for index, value in sums.items():
        values[index] = f"{value / norm:.6f}"
    return "[" + ",".join(values) + "]"


COLUMNS = ("id", "sector", "district", "title", "problem", "context", "approach",
           "evidence_outcome", "key_takeaway")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--count", type=int, default=100_000)
    parser.add_argument("--seed", type=int, default=17)
    args = parser.parse_args()

    rng = random.Random(args.seed)
    started = time.perf_counter()
    with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
        conn.execute("create schema if not exists bench")
        conn.execute("drop table if exists bench.insights")
        conn.execute(
            """create table bench.insights (
                 id int primary key, sector text, district text, title text, problem text,
                 context text, approach text, evidence_outcome text, key_takeaway text,
                 embedding vector(1536) not null)"""
        )
        with conn.cursor() as cursor:
            with cursor.copy(f"copy bench.insights ({', '.join(COLUMNS)}, embedding) from stdin") as copy:
                for i in range(1, args.count + 1):
                    insight = make_insight(rng, i)
                    copy.write_row([insight[c] for c in COLUMNS] + [vector_text(build_embedding_source(insight))])
                    if i % 20_000 == 0:
                        print(f"  {i:,} rows ({time.perf_counter() - started:.0f}s)")
        conn.execute("analyze bench.insights")
        size = conn.execute("select pg_size_pretty(pg_total_relation_size('bench.insights'))").fetchone()[0]
    print(f"Wrote {args.count:,} synthetic insights to bench.insights ({size}) in "
          f"{time.perf_counter() - started:.0f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
