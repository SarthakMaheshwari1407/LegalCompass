# Search at scale

> **All data here is synthetic.** 100,000 generated "insights" (templated
> texts across sectors, the 31 Karnataka districts, actors, methods and
> outcomes). No real posts. The retrieval-mode comparison uses the
> synthetic RAG eval library from Step 15.

**Measured:** 2026-12-11, one run per configuration.

## Setup

| | |
|---|---|
| Machine | Intel Core Ultra 5 322 (6 logical CPUs), 15.6 GB RAM, Windows 11 |
| Database | PostgreSQL 17.12 with pgvector 0.8.2, the local Supabase stack in Docker on the same machine |
| Data | 100,000 synthetic insights, 1536-dim vectors. 839 MB in total (46 MB heap; the vectors live in TOAST) |
| Load generator | k6 0.52.0 (Docker image `grafana/k6:0.52.0`), on the same machine |

### Why a local "hashing" embedder

Embedding 100,000 texts with Gemini would take about 100k paid API calls.
The free tier allows a few hundred a day. Instead, `EMBEDDING_PROVIDER=hashing`
(`agent-service/app/services/hashing_embedder.py`) maps words and word pairs
into 1536 signed buckets (blake2b feature hashing) and L2-normalises the
result.

- It is deterministic, free and has the same shape as the real vectors, so
  index build time, index size, latency and recall-vs-exact are meaningful.
- It is **not** a semantic model. Absolute retrieval quality on it means
  nothing, which is why retrieval quality (section 2) uses real Gemini
  embeddings on the small eval set.
- Templated synthetic text forms tight clusters. That probably flatters
  ivfflat (clusters line up with its lists) compared with real posts.

Generate the data (from `agent-service/`, about 1 minute):

```powershell
.\.venv\Scripts\python scripts\benchmark\generate_insights.py      # fills bench.insights
```

## 1. Vector index: exact vs ivfflat vs HNSW

```powershell
.\.venv\Scripts\python scripts\benchmark\vector_index_bench.py      # about 25 minutes
```

- 200 queries: new synthetic texts (different seed), embedded the same way.
- Top 10 by cosine distance, one query at a time.
- Latency is client-side, after a 20-query warm-up.
- Recall@10 is against the exact top 10 from a full scan. It is tie-aware:
  templated texts give some vectors exactly equal distances, so a result
  no farther than the true 10th neighbour counts as correct.
- Indexed runs set `enable_seqscan = off`, so the index is always measured.
- Builds are serial (`max_parallel_maintenance_workers = 0`): Docker gives
  the database 64 MB of `/dev/shm`, and a parallel HNSW build failed with
  "could not resize shared memory".

Raw results: `agent-service/scripts/benchmark/results/vector_index_bench.json`.

| index | setting | build | size | recall@10 | p50 | p95 |
|---|---|---|---|---|---|---|
| none (exact scan) | - | - | - | 1.0 | 381 ms | 635 ms |
| ivfflat lists=100 | probes=1 | 23.4 s | 782 MB | 0.973 | 8.4 ms | 26.0 ms |
| ivfflat lists=100 | probes=5 | | | 1.0 | 9.4 ms | 21.6 ms |
| ivfflat lists=100 | probes=10 | | | 1.0 | 13.6 ms | 22.0 ms |
| ivfflat lists=100 | probes=20 | | | 1.0 | 34.2 ms | 54.2 ms |
| ivfflat lists=316 (√n) | probes=1 | 28.6 s | 784 MB | 0.938 | 5.7 ms | 22.3 ms |
| ivfflat lists=316 | probes=5 | | | 0.991 | 5.7 ms | 17.8 ms |
| ivfflat lists=316 | probes=10 | | | 1.0 | 7.2 ms | 13.9 ms |
| ivfflat lists=316 | probes=20 | | | 1.0 | 12.8 ms | 26.7 ms |
| ivfflat lists=316 | probes=40 | | | 1.0 | 22.5 ms | 38.8 ms |
| ivfflat lists=1000 | probes=1 | 92.7 s | 789 MB | 0.792 | 8.8 ms | 19.4 ms |
| ivfflat lists=1000 | probes=10 | | | 0.995 | 15.0 ms | 56.3 ms |
| ivfflat lists=1000 | probes=30 | | | 1.0 | 8.9 ms | 21.2 ms |
| ivfflat lists=1000 | probes=60 | | | 1.0 | 14.0 ms | 21.8 ms |
| HNSW m=8, ef_construction=32 | ef_search=20 | 77.7 s | 736 MB | 0.689 | 6.8 ms | 15.6 ms |
| HNSW m=8, ef_construction=32 | ef_search=40 | | | 0.802 | 3.8 ms | 8.6 ms |
| HNSW m=8, ef_construction=32 | ef_search=100 | | | 0.912 | 4.6 ms | 12.4 ms |
| **HNSW m=16, ef_construction=64 (production)** | ef_search=20 | 137.7 s | 731 MB | 0.86 | 7.8 ms | 11.5 ms |
| **HNSW m=16, ef_construction=64** | **ef_search=40 (default)** | | | **0.93** | **3.4 ms** | **5.8 ms** |
| HNSW m=16, ef_construction=64 | ef_search=100 | | | 0.96 | 6.7 ms | 17.1 ms |
| HNSW m=16, ef_construction=64 | ef_search=200 | | | 0.98 | 5.9 ms | 11.4 ms |

What this shows:
- Any index is 50–100× faster than the exact scan (381 ms) at 100k rows.
- HNSW has the lowest and steadiest latency, but recall is set at query
  time by `ef_search`: the default 40 gives 0.93 here. Raising it to
  100–200 costs a few milliseconds.
- HNSW builds slowly (138 s serially for m=16). ivfflat builds in about
  25 s and reached recall 1.0 with a few probes, but see the clustering
  caveat above: on real, less clustered text ivfflat usually needs more
  probes, and its lists go stale as data changes (it has to be rebuilt).
- Latencies are noisy (single runs on a laptop shared with Docker): sub-10 ms
  differences between rows are not significant.

Decision: keep HNSW m=16, ef_construction=64 (already in production). The
index doesn't need retraining as posts are added. If recall matters more
than ~3 ms, set `hnsw.ef_search = 100` in `match_posts`.

## 2. Retrieval quality: lexical vs vector vs hybrid

Real Gemini embeddings (`gemini-embedding-001`), on the synthetic RAG eval
library from Step 15. About 83 embedding calls, no generation.

```powershell
.\.venv\Scripts\python scripts\benchmark\retrieval_modes_bench.py
```

The 12 "hard paraphrases" (`scripts/eval/rag_dataset/hard_paraphrases.json`)
avoid each insight's key terms. For example, "money for women whose
husbands died" stands in for "widow pensions".

| question set | lexical recall@5 / MRR | vector recall@5 / MRR | hybrid (RRF) recall@5 / MRR |
|---|---|---|---|
| original questions (44) | 1.0 / 0.989 | 0.977 / 0.966 | 1.0 / 1.0 |
| paraphrases (19) | 1.0 / 1.0 | 1.0 / 1.0 | 1.0 / 1.0 |
| hard paraphrases (12) | 0.833 / 0.674 | 1.0 / 1.0 | 1.0 / 0.854 |

Raw results: `agent-service/scripts/benchmark/results/retrieval_modes_bench.json`.

- Lexical search breaks when the words change (0.833 recall on hard
  paraphrases). Vector search doesn't.
- Hybrid keeps full recall on every set. On hard paraphrases it ranks the
  right post lower than vector alone (MRR 0.854): RRF gives equal weight to
  lexical matches, which on these questions are wrong.
- On the original questions, vector alone was 1.0 / 1.0 in an earlier run
  and 0.977 / 0.966 in this one. The embedding API doesn't return
  bit-identical vectors run to run, so treat ±0.03 as noise.
- 75 questions is small. These numbers show the direction, not a precise
  score.

## 3. Load test: search and similar cases at 100k posts

Setup:
1. Copy the synthetic insights into `posts`, as approved public posts of a
   throwaway "Benchmark org (synthetic)". This rebuilds the production HNSW
   index (about 3 minutes):
   `.\.venv\Scripts\python scripts\benchmark\bench_posts.py load`
2. Run the web app as a production build on :3100:
   `npm run build && npx next start -p 3100`.
3. Run agent-service with FakeLLM for the re-rank step and the hashing
   embedder for the query vector, with rate limits raised out of the way:
   `APP_ENV=test AI_PROVIDER=fake FAKE_LLM_LATENCY_MS=0 EMBEDDING_PROVIDER=hashing AI_RATE_PER_USER_PER_MIN=10000000 AI_RATE_PER_ORG_PER_MIN=10000000`.
4. Run k6 (constant arrival rate, 30 s per rate, signed in as the seeded
   reader):
   `bash scripts/benchmark/run_load.sh search "1 2 4 8"` and
   `bash scripts/benchmark/run_load.sh similar "1 2 4"`.
5. Clean up afterwards: `bench_posts.py unload`.

Raw k6 summaries: `agent-service/scripts/benchmark/results/load/`.

| endpoint | requested rps | achieved rps | p50 | p95 | p99 | failed |
|---|---|---|---|---|---|---|
| `GET /api/search?q=…` | 1 | 1.0 | 702 ms | 1,011 ms | 1,110 ms | 0% |
| | 2 | 2.0 | 700 ms | 880 ms | 918 ms | 0% |
| | 4 | 3.8 | 970 ms | 3,294 ms | 3,746 ms | 0% |
| | 8 | 5.2 | 6,895 ms | 14,023 ms | 15,123 ms | 5.2% |
| `POST /api/agent/similar-cases` | 1 | 1.0 | 864 ms | 10,410 ms* | 10,795 ms | 0% |
| | 2 | 2.0 | 848 ms | 1,829 ms | 1,903 ms | 0% |
| | 4 | 3.9 | 1,293 ms | 2,438 ms | 2,638 ms | 0% |

\* The 1 rps similar-cases run was the first after a restart. Its first
requests were cold (8 s for the very first one), so its p95 shows the cold
start, not steady state.

**Where p95 crosses 500 ms: below 1 request per second.** A single search
request already takes about 0.7 s at 100k posts, so p95 is over 500 ms
even at 1 rps. Throughput tops out at about 4–5 rps: at 8 rps requested,
k6 achieved only 5.2, latency grew to seconds and 5% failed.

### The bottleneck: the database, specifically the search query

During the 4 rps search run, `docker stats` showed the database container
at **~570% CPU (of 6 cores)**, with PostgREST at 8%. The database is CPU-bound.

`/api/search` with a text query becomes, through PostgREST:

```sql
select … from posts
where (title ilike '%q%' or problem ilike '%q%' or key_takeaway ilike '%q%' or context ilike '%q%')
order by created_at desc limit 20;
```

`EXPLAIN ANALYZE` on 100k posts:

| | time |
|---|---|
| as superuser (no RLS) | 117–147 ms, parallel sequential scan |
| as the signed-in reader (RLS applied) | **343 ms**: the scan checks every row against the select policies; 94,984 rows removed by the filter |
| `match_posts` (vector search behind similar cases) | 51 ms, uses the HNSW index |

So there are two problems:
1. **`ILIKE '%q%'` can't use an index.** A leading wildcard forces a scan of
   every row, on four text columns, and Postgres uses parallel workers.
   That's why a handful of concurrent requests fill all 6 cores.
2. **RLS runs its functions once per row.** The posts select policies call
   `auth.uid()` and `is_verified_org(auth.uid())` directly, so Postgres
   evaluates them for each of the 100k rows. Wrapping them as
   `(select auth.uid())` makes them run once per query. In a rolled-back
   test the same query went from **434 ms to 272 ms** (median of 5, same
   20 rows returned). Nothing was changed in the schema.

Similar cases has the same shape: the vector search itself is 51 ms, but
the endpoint also makes several sequential REST calls (visibility checks,
post fetch, usage logging) on a database that's already busy.

### Fixes (not applied in this step)

Ordered by expected gain:
1. Search with the existing full-text index (`posts_fts_idx`,
   `websearch_to_tsquery`), or add `pg_trgm` GIN indexes if substring
   matching must stay. Either turns the 100k-row scan into an index lookup.
2. Rewrite the posts RLS policies in the `(select auth.uid())` form. It
   evaluates once per statement and doesn't change who can see what. The
   RLS tests in `agent-service/tests/test_rls.py` must still pass.
3. Re-run this load test to measure the new crossing point.

These change search behaviour and security policies, so they belong in
their own reviewed PR, not in a benchmark step.

## Caveats

- One run per configuration, on a laptop, with the load generator,
  web server, agent-service and database all on the same machine.
- Synthetic, templated data and a non-semantic embedder (section 1); real
  Gemini embeddings only on the 75-question eval set (section 2).
- The load test uses FakeLLM with no latency for re-ranking, so it measures
  everything except the model call. With a real model, similar cases would
  add the model's latency on top.
- Not measured yet: the load test with the fixes above, and HNSW
  `ef_search` above 40 under load.
