"""Benchmark the ingestion pipeline with a SIMULATED LLM.

    cd agent-service
    .venv/Scripts/python scripts/benchmark/pipeline_bench.py                  # defaults below
    .venv/Scripts/python scripts/benchmark/pipeline_bench.py --docs 200 --configs 1x1,1x8

For each configuration "PxS" (P worker processes, S slots each) it:
  1. creates a throwaway verified org and inserts N submissions in one
     statement (the trigger queues their extract jobs, all at the same instant);
  2. starts P real worker processes (`python -m`-style, the real Worker and
     Pipeline) and waits until every submission reaches a final state:
     draft ready, waiting for review, or dead;
  3. reads every timestamp back from the database and reports throughput,
     p50/p95/p99 upload→draft time, retries and dead jobs;
  4. deletes the org (which removes its submissions, jobs and posts).

What is real: Postgres, the job queue (SKIP LOCKED, leases, fencing),
the worker processes, extraction, the deterministic PII detector, chunking,
checkpoints, envelope encryption, the database writes.
What is simulated: the LLM. FakeLLM sleeps FAKE_LLM_LATENCY_MS per call and
can inject 429s at --failure-rate. Storage downloads are replaced by
regenerating each document's synthetic text from its seed (no network).

Safety: this script sets APP_ENV=test and AI_PROVIDER=fake before importing
the app, so .env is never read and the real Gemini API can't be called. Stop
any other worker first: it would take these jobs and spend real API calls.
Results go to scripts/benchmark/results/pipeline_bench.json.
"""

from __future__ import annotations

import os

# ---- test mode BEFORE anything imports the app ---------------------------
os.environ["APP_ENV"] = "test"
os.environ["AI_PROVIDER"] = "fake"
for _key in ("GEMINI_API_KEY", "ANTHROPIC_API_KEY"):
    os.environ.pop(_key, None)
os.environ.setdefault("DATABASE_URL", "postgresql://postgres:postgres@127.0.0.1:54322/postgres")
# A throwaway encryption key for this run's (deleted afterwards) extracted text.
if "EXTRACTED_TEXT_MASTER_KEY" not in os.environ:
    import base64

    os.environ["EXTRACTED_TEXT_MASTER_KEY"] = base64.urlsafe_b64encode(os.urandom(32)).decode().rstrip("=")
    os.environ["EXTRACTED_TEXT_KEY_ID"] = "bench"

import argparse  # noqa: E402
import asyncio  # noqa: E402
import json  # noqa: E402
import platform  # noqa: E402
import random  # noqa: E402
import statistics  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402
import tempfile  # noqa: E402
import time  # noqa: E402
import uuid  # noqa: E402
from pathlib import Path  # noqa: E402

HERE = Path(__file__).resolve().parent
AGENT = HERE.parents[1]
sys.path.insert(0, str(AGENT))
sys.path.insert(0, str(AGENT / "scripts" / "eval"))

import psycopg  # noqa: E402

RESULTS = HERE / "results" / "pipeline_bench.json"
DATABASE_URL = os.environ["DATABASE_URL"]
SERVICE_CLAIMS = json.dumps({"role": "service_role"})

# Document sizes in characters, and how often each occurs. 12,000 characters
# is one redaction chunk; above 3 chunks (the 45k bucket) a document goes to
# manual review by design, so ~8% of documents end there instead of in a draft.
SIZES = [2_000, 6_000, 12_000, 20_000, 30_000, 45_000]
SIZE_WEIGHTS = [20, 25, 20, 15, 12, 8]


# ---------------------------------------------------------------------------
# Synthetic documents (deterministic, so worker processes can regenerate them)
# ---------------------------------------------------------------------------

def make_text(run_seed: int, index: int) -> str:
    from build_redaction_dataset import build  # the eval set's note generator

    rng = random.Random(run_seed * 1_000_003 + index)
    target = rng.choices(SIZES, SIZE_WEIGHTS)[0]
    parts: list[str] = []
    length = 0
    while length < target:
        note = build(rng, rng.randint(1, 9)).text  # 1-9: never the PII-free notes
        parts.append(note)
        length += len(note) + 2
    return "\n\n".join(parts)[: target + 500]


def path_for(org_id: str, run_seed: int, index: int) -> str:
    return f"{org_id}/bench-{run_seed}-{index}.txt"


async def synthetic_download(storage_path: str) -> bytes:
    name = storage_path.rsplit("/", 1)[1]  # bench-<seed>-<index>.txt
    _, seed, index = name[: -len(".txt")].split("-")
    return make_text(int(seed), int(index)).encode("utf-8")


async def no_remove(paths: list[str]) -> None:
    return None


# ---------------------------------------------------------------------------
# Worker process
# ---------------------------------------------------------------------------

async def run_worker(slots: int, stop_file: str, worker_id: str) -> None:
    from app.worker.db import create_pool
    from app.worker.pipeline import Pipeline
    from app.worker.runner import Worker, WorkerConfig

    config = WorkerConfig(concurrency=slots, poll_seconds=0.2)  # real lease, backoff, retries
    async with create_pool(DATABASE_URL, max_size=slots * 2 + 2) as pool:
        pipeline = Pipeline(pool, download=synthetic_download, remove=no_remove)
        handlers = {
            stage: handler for stage, handler in pipeline.handlers().items()
            if stage in ("extract", "redact", "structure")
        }
        worker = Worker(pool, handlers=handlers, config=config, worker_id=worker_id)

        async def stop_when_told() -> None:
            while not os.path.exists(stop_file):
                await asyncio.sleep(0.5)
            worker.stop()

        await asyncio.gather(worker.run(), stop_when_told())


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------

def connect() -> psycopg.Connection:
    conn = psycopg.connect(DATABASE_URL, autocommit=True)
    conn.execute("select set_config('request.jwt.claims', %s, false)", [SERVICE_CLAIMS])
    return conn


def create_org(conn: psycopg.Connection) -> str:
    org_id = str(uuid.uuid4())
    conn.execute("insert into auth.users (id, email) values (%s, %s)", [org_id, f"bench-{org_id}@bench.test"])
    conn.execute("update profiles set role = 'org' where id = %s", [org_id])
    conn.execute(
        "insert into organizations (id, org_name, verified) values (%s, 'Benchmark org', true)", [org_id]
    )
    return org_id


def enqueue(conn: psycopg.Connection, org_id: str, run_seed: int, docs: int) -> None:
    """All N uploads in one statement: they share one created_at, like a burst."""
    conn.execute(
        """insert into raw_submissions (org_id, source_type, original_filename, storage_path)
           select %(org)s::uuid, 'session_notes', 'bench-' || i || '.txt',
                  %(org)s::text || '/bench-' || %(seed)s::text || '-' || i || '.txt'
           from generate_series(1, %(n)s) i""",
        {"org": org_id, "seed": run_seed, "n": docs},
    )


FINAL_STATE_SQL = """
select rs.id,
       rs.created_at,
       case
         when exists (select 1 from ingestion_jobs j where j.submission_id = rs.id and j.status = 'dead') then 'dead'
         when exists (select 1 from ingestion_jobs j where j.submission_id = rs.id
                      and j.stage = 'structure' and j.status = 'succeeded') then 'draft'
         when exists (select 1 from ingestion_jobs j where j.submission_id = rs.id
                      and j.stage = 'redact' and j.status = 'waiting_review') then 'review'
       end as outcome,
       (select max(j.updated_at) from ingestion_jobs j where j.submission_id = rs.id) as finished_at,
       (select coalesce(sum(greatest(j.attempts - 1, 0)), 0) from ingestion_jobs j
        where j.submission_id = rs.id) as retries
from raw_submissions rs
where rs.org_id = %s
"""


def unfinished(conn: psycopg.Connection, org_id: str) -> int:
    return conn.execute(
        f"select count(*) from ({FINAL_STATE_SQL}) s where outcome is null", [org_id]
    ).fetchone()[0]


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    if len(values) == 1:
        return values[0]
    return statistics.quantiles(values, n=100, method="inclusive")[int(p) - 1]


def run_config(processes: int, slots: int, docs: int, latency_ms: int, failure_rate: float,
               run_seed: int, timeout_s: float) -> dict:
    label = f"{processes}x{slots}" + (f" + {failure_rate:.0%} 429s" if failure_rate else "")
    print(f"\n== {label}: {docs} docs, {latency_ms} ms simulated LLM latency")
    conn = connect()
    org_id = create_org(conn)
    stop_file = os.path.join(tempfile.gettempdir(), f"bench-stop-{uuid.uuid4().hex}")
    workers: list[subprocess.Popen] = []
    try:
        enqueue(conn, org_id, run_seed, docs)
        env = {
            **os.environ,
            "FAKE_LLM_LATENCY_MS": str(latency_ms),
            "FAKE_LLM_FAILURE_RATE": str(failure_rate),
            "FAKE_LLM_ERRORS": "429",
        }
        started = time.perf_counter()
        for p in range(processes):
            workers.append(subprocess.Popen(
                [sys.executable, __file__, "_worker", "--slots", str(slots),
                 "--stop-file", stop_file, "--worker-id", f"bench-{p}"],
                env={**env, "FAKE_LLM_SEED": str(run_seed + p)},
                cwd=AGENT,
            ))

        last_report = 0.0
        while (left := unfinished(conn, org_id)) > 0:
            elapsed = time.perf_counter() - started
            if elapsed > timeout_s:
                raise TimeoutError(f"{left} documents still unfinished after {timeout_s:.0f}s")
            if elapsed - last_report >= 30:
                print(f"   {docs - left}/{docs} done after {elapsed:.0f}s")
                last_report = elapsed
            time.sleep(1)
        wall_s = time.perf_counter() - started

        Path(stop_file).touch()
        for worker in workers:
            worker.wait(timeout=60)

        rows = conn.execute(FINAL_STATE_SQL, [org_id]).fetchall()
        start = min(r[1] for r in rows)
        end = max(r[3] for r in rows)
        span_min = (end - start).total_seconds() / 60
        draft_s = [(r[3] - r[1]).total_seconds() for r in rows if r[2] == "draft"]
        outcomes = {o: sum(1 for r in rows if r[2] == o) for o in ("draft", "review", "dead")}
        result = {
            "config": label,
            "processes": processes,
            "slots_per_process": slots,
            "total_slots": processes * slots,
            "docs": docs,
            "simulated_llm_latency_ms": latency_ms,
            "failure_rate_429": failure_rate,
            "wall_seconds": round(wall_s, 1),
            "throughput_docs_per_min": round(len(rows) / span_min, 1),
            "upload_to_draft_seconds": {
                "p50": round(percentile(draft_s, 50), 1),
                "p95": round(percentile(draft_s, 95), 1),
                "p99": round(percentile(draft_s, 99), 1),
            },
            "outcomes": outcomes,
            "retries": int(sum(r[4] for r in rows)),
            "dead_jobs": outcomes["dead"],
        }
        print(f"   {result['throughput_docs_per_min']} docs/min, p50 {result['upload_to_draft_seconds']['p50']}s, "
              f"p95 {result['upload_to_draft_seconds']['p95']}s, retries {result['retries']}, outcomes {outcomes}")
        return result
    finally:
        Path(stop_file).touch()
        for worker in workers:
            if worker.poll() is None:
                worker.kill()
        conn.execute("delete from llm_usage where org_id = %s", [org_id])
        conn.execute("delete from auth.users where id = %s", [org_id])  # cascades the rest
        conn.close()
        Path(stop_file).unlink(missing_ok=True)


def machine() -> dict:
    info = {
        "os": platform.platform(),
        "processor": platform.processor(),
        "logical_cpus": os.cpu_count(),
        "python": platform.python_version(),
    }
    if sys.platform == "win32":
        try:
            ps = subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 "(Get-CimInstance Win32_Processor).Name; "
                 "[math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory/1GB,1)"],
                capture_output=True, text=True, timeout=30,
            ).stdout.strip().splitlines()
            info["cpu"], info["ram_gb"] = ps[0].strip(), float(ps[1])
        except Exception:  # noqa: BLE001 - best effort
            pass
    with psycopg.connect(DATABASE_URL) as conn:
        info["postgres"] = conn.execute("select version()").fetchone()[0].split(",")[0]
    return info


def main() -> int:
    parser = argparse.ArgumentParser(description="Ingestion pipeline benchmark (simulated LLM).")
    parser.add_argument("--docs", type=int, default=500)
    parser.add_argument("--latency-ms", type=int, default=2000)
    parser.add_argument("--configs", default="1x1,1x2,1x4,1x8,2x4",
                        help="comma list of PROCESSESxSLOTS")
    parser.add_argument("--failure-rate", type=float, default=0.2,
                        help="429 rate for the extra failure run (0 to skip it)")
    parser.add_argument("--failure-config", default="2x4")
    parser.add_argument("--timeout-minutes", type=float, default=90)
    parser.add_argument("--seed", type=int, default=12)
    args = parser.parse_args()

    with connect() as conn:
        busy = conn.execute(
            """select count(*) from ingestion_jobs
               where status in ('queued', 'running') and stage <> 'retention_sweep'"""
        ).fetchone()[0]
    if busy:
        print(f"{busy} other jobs are queued or running; finish them (or reset the DB) first.")
        return 1

    runs = [(c, 0.0) for c in args.configs.split(",")]
    if args.failure_rate > 0:
        runs.append((args.failure_config, args.failure_rate))

    results = []
    for config, failure_rate in runs:
        processes, slots = (int(x) for x in config.lower().split("x"))
        # Same seed for every run: every configuration processes the same documents.
        results.append(run_config(processes, slots, args.docs, args.latency_ms, failure_rate,
                                  args.seed, args.timeout_minutes * 60))

    print("\n| config | slots | docs/min | p50 s | p95 s | p99 s | retries | review | dead |")
    print("|---|---|---|---|---|---|---|---|---|")
    for r in results:
        lat = r["upload_to_draft_seconds"]
        print(f"| {r['config']} | {r['total_slots']} | {r['throughput_docs_per_min']} | {lat['p50']} | "
              f"{lat['p95']} | {lat['p99']} | {r['retries']} | {r['outcomes']['review']} | {r['dead_jobs']} |")

    RESULTS.parent.mkdir(parents=True, exist_ok=True)
    payload = {"command": " ".join(["python", "scripts/benchmark/pipeline_bench.py", *sys.argv[1:]]),
               "machine": machine(), "runs": results}
    RESULTS.write_text(json.dumps(payload, indent=2, default=str) + "\n", encoding="utf-8", newline="\n")
    print(f"\nWrote {RESULTS}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "_worker":
        worker_args = argparse.ArgumentParser()
        worker_args.add_argument("_worker")
        worker_args.add_argument("--slots", type=int, required=True)
        worker_args.add_argument("--stop-file", required=True)
        worker_args.add_argument("--worker-id", required=True)
        a = worker_args.parse_args()
        if sys.platform == "win32":
            asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
        asyncio.run(run_worker(a.slots, a.stop_file, a.worker_id))
        raise SystemExit(0)
    raise SystemExit(main())
