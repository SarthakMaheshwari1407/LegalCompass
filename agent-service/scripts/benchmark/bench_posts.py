"""Copy the SYNTHETIC bench.insights into the app's posts table, and remove them.

    cd agent-service
    .venv/Scripts/python scripts/benchmark/bench_posts.py load     # 100k approved, public posts
    .venv/Scripts/python scripts/benchmark/bench_posts.py unload   # deletes them all again

For the load test, so /api/search and /api/agent/similar-cases search a
100,000-post library. The posts belong to a throwaway verified org
("Benchmark org (synthetic)"); unloading deletes that org and, through the
cascade, every post.

Loading drops the production HNSW index first and rebuilds it afterwards
with the same settings (m = 16, ef_construction = 64): one bulk build is
much faster than 100,000 incremental inserts.
"""

from __future__ import annotations

import sys
import time
import uuid

import psycopg

DATABASE_URL = "postgresql://postgres:postgres@127.0.0.1:54322/postgres"
ORG_NAME = "Benchmark org (synthetic)"
SERVICE = """select set_config('request.jwt.claims', '{"role":"service_role"}', false)"""


def load(conn: psycopg.Connection) -> None:
    started = time.perf_counter()
    org_id = uuid.uuid4()
    conn.execute(SERVICE)
    conn.execute("insert into auth.users (id, email) values (%s, %s)", [org_id, f"bench-{org_id}@bench.test"])
    conn.execute("update profiles set role = 'org' where id = %s", [org_id])
    conn.execute("insert into organizations (id, org_name, verified) values (%s, %s, true)", [org_id, ORG_NAME])

    conn.execute("drop index if exists posts_embedding_idx")
    conn.execute(
        """insert into posts (org_id, status, visibility, title, problem, context, approach,
                              evidence_outcome, key_takeaway, sector, geography, embedding)
           select %s, 'approved', 'public', title, problem, context, approach,
                  evidence_outcome, key_takeaway, array[sector], district, embedding
           from bench.insights""",
        [org_id],
    )
    print(f"  inserted posts ({time.perf_counter() - started:.0f}s); rebuilding the HNSW index…")
    conn.execute("set maintenance_work_mem = '1GB'")
    conn.execute("set max_parallel_maintenance_workers = 0")  # Docker's 64 MB /dev/shm
    conn.execute(
        "create index posts_embedding_idx on posts using hnsw (embedding vector_cosine_ops) "
        "with (m = 16, ef_construction = 64)"
    )
    conn.execute("analyze posts")
    count = conn.execute("select count(*) from posts where org_id = %s", [org_id]).fetchone()[0]
    print(f"Loaded {count:,} synthetic posts in {time.perf_counter() - started:.0f}s")


def unload(conn: psycopg.Connection) -> None:
    started = time.perf_counter()
    conn.execute(SERVICE)
    orgs = [r[0] for r in conn.execute("select id from organizations where org_name = %s", [ORG_NAME]).fetchall()]
    for org_id in orgs:
        conn.execute("delete from llm_usage where org_id = %s", [org_id])
        conn.execute("delete from search_logs where user_id = %s", [org_id])
        conn.execute("delete from auth.users where id = %s", [org_id])  # cascades to the posts
    conn.execute("vacuum analyze posts")
    print(f"Removed {len(orgs)} benchmark org(s) and their posts in {time.perf_counter() - started:.0f}s")


if __name__ == "__main__":
    action = sys.argv[1] if len(sys.argv) > 1 else ""
    if action not in ("load", "unload"):
        raise SystemExit("usage: bench_posts.py load|unload")
    with psycopg.connect(DATABASE_URL, autocommit=True) as connection:
        (load if action == "load" else unload)(connection)
