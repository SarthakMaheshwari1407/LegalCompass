"""Compare pgvector indexes on bench.insights (SYNTHETIC data; run generate_insights.py first).

    cd agent-service
    .venv/Scripts/python scripts/benchmark/vector_index_bench.py
    .venv/Scripts/python scripts/benchmark/vector_index_bench.py --queries 100 --quick

For each configuration: build time, index size, p50/p95 query latency
(client-side, one query at a time, top 10 by cosine distance) and recall@10
against exact search (the true 10 nearest neighbours, from a full scan).

Recall is tie-aware: templated synthetic texts give some vectors exactly the
same distance to a query, so any result no farther than the true 10th
neighbour counts as correct (otherwise equally-near results would count as
misses). Indexed runs set enable_seqscan = off so the index is measured even
where the planner would prefer a scan, and every timed run follows an
untimed warm-up pass.
Queries are 200 new synthetic insights' texts, embedded the same way as the
data, so they look like the data but aren't in it.
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

import psycopg  # noqa: E402

from app.services.embeddings import build_embedding_source  # noqa: E402
from generate_insights import DATABASE_URL, make_insight, vector_text  # noqa: E402

RESULTS = HERE / "results" / "vector_index_bench.json"
QUERY = "select id, embedding <=> %s::vector as d from bench.insights order by embedding <=> %s::vector limit 10"

IVFFLAT = [(100, [1, 5, 10, 20]), (316, [1, 5, 10, 20, 40]), (1000, [1, 10, 30, 60])]
HNSW = [((8, 32), [20, 40, 100]), ((16, 64), [20, 40, 100, 200])]
QUICK_IVFFLAT = [(316, [1, 10, 40])]
QUICK_HNSW = [((16, 64), [40, 100])]


def percentile(values: list[float], p: int) -> float:
    return statistics.quantiles(values, n=100, method="inclusive")[p - 1]


def run_queries(conn, queries: list[str]) -> tuple[list[list[float]], list[float]]:
    """Distances of the 10 results per query, and per-query latency in ms."""
    for q in queries[:20]:  # warm-up, not timed
        conn.execute(QUERY, [q, q]).fetchall()
    results, latencies = [], []
    for q in queries:
        started = time.perf_counter()
        rows = conn.execute(QUERY, [q, q]).fetchall()
        latencies.append((time.perf_counter() - started) * 1000)
        results.append([float(r[1]) for r in rows])
    return results, latencies


def recall(found: list[list[float]], truth: list[list[float]]) -> float:
    """Tie-aware recall@10: a result counts if it's no farther than the true 10th neighbour."""
    total = 0.0
    for got, exact in zip(found, truth, strict=True):
        cutoff = exact[-1] + 1e-6
        total += min(len(exact), sum(1 for d in got if d <= cutoff)) / len(exact)
    return total / len(truth)


def uses_index(conn, query: str, name: str) -> bool:
    plan = "\n".join(r[0] for r in conn.execute(f"explain {QUERY}", [query, query]).fetchall())
    return name in plan


def summary(latencies: list[float]) -> dict:
    return {"p50_ms": round(percentile(latencies, 50), 2), "p95_ms": round(percentile(latencies, 95), 2)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--queries", type=int, default=200)
    parser.add_argument("--quick", action="store_true", help="one ivfflat and one HNSW config")
    args = parser.parse_args()

    rng = random.Random(4242)  # different seed from the data: queries are new texts
    queries = [vector_text(build_embedding_source(make_insight(rng, i))) for i in range(args.queries)]
    ivfflat, hnsw = (QUICK_IVFFLAT, QUICK_HNSW) if args.quick else (IVFFLAT, HNSW)
    out: dict = {"queries": args.queries, "configs": []}

    with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
        rows = conn.execute("select count(*) from bench.insights").fetchone()[0]
        out["rows"] = rows
        out["table_size"] = conn.execute("select pg_size_pretty(pg_relation_size('bench.insights'))").fetchone()[0]
        conn.execute("drop index if exists bench.bench_ivf, bench.bench_hnsw")
        conn.execute("set maintenance_work_mem = '1GB'")
        # Serial builds: a parallel HNSW build keeps the graph in shared memory,
        # and Docker gives the database container only 64 MB of /dev/shm.
        conn.execute("set max_parallel_maintenance_workers = 0")
        conn.execute("set jit = off")  # JIT compile time would distort single-query latency

        print(f"{rows:,} rows. Exact search (no index)…")
        conn.execute("vacuum analyze bench.insights")
        truth, latencies = run_queries(conn, queries)
        out["configs"].append({"index": "none (exact scan)", "params": "-", "build_seconds": 0,
                               "index_size": "-", "recall_at_10": 1.0, **summary(latencies)})

        for lists, probe_values in ivfflat:
            print(f"ivfflat lists={lists}: building…")
            started = time.perf_counter()
            conn.execute(f"create index bench_ivf on bench.insights using ivfflat (embedding vector_cosine_ops) with (lists = {lists})")
            build = time.perf_counter() - started
            size = conn.execute("select pg_size_pretty(pg_relation_size('bench.bench_ivf'))").fetchone()[0]
            conn.execute("set enable_seqscan = off")
            conn.execute(f"set ivfflat.probes = {probe_values[0]}")
            assert uses_index(conn, queries[0], "bench_ivf"), "planner did not use the ivfflat index"
            for probes in probe_values:
                conn.execute(f"set ivfflat.probes = {probes}")
                found, latencies = run_queries(conn, queries)
                out["configs"].append({"index": f"ivfflat lists={lists}", "params": f"probes={probes}",
                                       "build_seconds": round(build, 1), "index_size": size,
                                       "recall_at_10": round(recall(found, truth), 3), **summary(latencies)})
                print(f"   probes={probes}: recall {out['configs'][-1]['recall_at_10']}, p50 {out['configs'][-1]['p50_ms']} ms")
            conn.execute("drop index bench.bench_ivf")
            conn.execute("reset enable_seqscan")

        for (m, ef_construction), ef_values in hnsw:
            print(f"hnsw m={m} ef_construction={ef_construction}: building…")
            started = time.perf_counter()
            conn.execute(f"create index bench_hnsw on bench.insights using hnsw (embedding vector_cosine_ops) with (m = {m}, ef_construction = {ef_construction})")
            build = time.perf_counter() - started
            size = conn.execute("select pg_size_pretty(pg_relation_size('bench.bench_hnsw'))").fetchone()[0]
            conn.execute("set enable_seqscan = off")
            assert uses_index(conn, queries[0], "bench_hnsw"), "planner did not use the HNSW index"
            for ef in ef_values:
                conn.execute(f"set hnsw.ef_search = {ef}")
                found, latencies = run_queries(conn, queries)
                out["configs"].append({"index": f"hnsw m={m} ef_construction={ef_construction}", "params": f"ef_search={ef}",
                                       "build_seconds": round(build, 1), "index_size": size,
                                       "recall_at_10": round(recall(found, truth), 3), **summary(latencies)})
                print(f"   ef_search={ef}: recall {out['configs'][-1]['recall_at_10']}, p50 {out['configs'][-1]['p50_ms']} ms")
            conn.execute("drop index bench.bench_hnsw")
            conn.execute("reset enable_seqscan")

    print("\n| index | params | build | size | recall@10 | p50 | p95 |\n|---|---|---|---|---|---|---|")
    for c in out["configs"]:
        print(f"| {c['index']} | {c['params']} | {c['build_seconds']} s | {c['index_size']} | "
              f"{c['recall_at_10']} | {c['p50_ms']} ms | {c['p95_ms']} ms |")
    RESULTS.parent.mkdir(parents=True, exist_ok=True)
    RESULTS.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"\nWrote {RESULTS}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
