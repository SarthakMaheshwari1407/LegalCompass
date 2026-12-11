# Benchmarks

## Ingestion pipeline: **simulated LLM latency**

> **The LLM is simulated.** Every model call is FakeLLM sleeping 2,000 ms;
> no real model was called. These numbers measure the queue, the database,
> the worker processes and the pipeline code around a fixed-latency model.
> They are **not** real Gemini throughput.

**Measured:** 2026-12-11, one run per configuration.

### Setup

| | |
|---|---|
| Machine | Intel Core Ultra 5 322 (6 logical CPUs), 15.6 GB RAM, Windows 11 |
| Database | PostgreSQL 17.12, the local Supabase stack in Docker on the same machine |
| Runtime | Python 3.11.9; the real `Worker` and `Pipeline` code, in separate OS processes |
| LLM | FakeLLM, 2,000 ms per call; 429s injected only in the last run |
| Storage | simulated: each worker regenerates the document's text from its seed (no network) |
| Workload | 200 synthetic notes per run, all enqueued in one statement (a burst). Sizes 2k to 45k characters; the largest (about 8%) exceed 3 redaction chunks and stop at manual review by design |

What is real in each run:
- the job queue (SKIP LOCKED, leases, fencing, retries with backoff);
- extraction, the deterministic PII detector, chunking and checkpoints;
- envelope encryption and every database write.

Command (from `agent-service/`):

```powershell
.\.venv\Scripts\python scripts\benchmark\pipeline_bench.py --docs 200 --latency-ms 2000
```

The script's default is 500 documents. I ran 200 because the single-slot
run alone would take about 35 minutes at 500. Raw results:
`agent-service/scripts/benchmark/results/pipeline_bench.json`.

### Results

"Slots" = worker processes × concurrent jobs per process. Latency is from
upload to draft ready, for the documents that reached a draft.

| config | slots | docs/min | p50 | p95 | p99 | retries | to review | dead |
|---|---|---|---|---|---|---|---|---|
| 1 process × 1 | 1 | 13.8 | 685 s | 850 s | 865 s | 0 | 17 | 0 |
| 1 process × 2 | 2 | 25.2 | 328 s | 468 s | 475 s | 0 | 24 | 0 |
| 1 process × 4 | 4 | 58.6 | 159 s | 201 s | 205 s | 0 | 16 | 0 |
| 1 process × 8 | 8 | 97.8 | 100 s | 121 s | 123 s | 0 | 12 | 0 |
| 2 processes × 4 | 8 | **114.1** | 83 s | 103 s | 105 s | 0 | 18 | 0 |
| 2 processes × 4, **20% of calls 429** | 8 | 40.3 | 94 s | 186 s | 226 s | 128 | 10 | **0** |

### What the numbers say

**The bottleneck is time spent waiting on the model.**
- Every document needs about 4 s of model calls in sequence:
  - redaction: one round of up to 3 chunks in parallel (2 s);
  - then structuring (2 s);
  - the largest documents instead take two rounds of redaction and stop
    for review, which is also about 4 s.
- So the ceiling is roughly **15 docs/min per slot**, set by latency × calls
  per document, not by the database or the queue.

| config | measured | ceiling (15/min × slots) | share of ceiling |
|---|---|---|---|
| 1×1 | 13.8 | 15 | 92% |
| 1×2 | 25.2 | 30 | 84% |
| 1×4 | 58.6 | 60 | 98% |
| 1×8 | 97.8 | 120 | 82% |
| 2×4 | 114.1 | 120 | 95% |

**Throughput grows with slots almost linearly.** With 8 slots, two processes
of 4 beat one process of 8 (114 vs 98 docs/min). A likely reason is the CPU
work between model calls, which shares one Python process: extraction, the
regex detector, encryption and JSON handling. I haven't profiled it, so
that is a hypothesis, not a measurement. (The 1×2 run is also below trend; with one
run per configuration I can't tell noise from cause.)

**Latency here is mostly waiting in the queue.** All 200 documents arrive at
once, so the median document waits for about half the backlog. The
processing itself is about 4 s per document. These percentiles describe
draining a burst, not the latency of a single upload on an idle system.

**429s hurt throughput but lost nothing.**
- With 20% of calls rejected, throughput fell by 65% (114 → 40 docs/min)
  and p95 rose from 103 s to 186 s.
- There were 128 retries, and every document still finished; none died.
- The tail comes from exponential backoff with jitter (about 30 s after a
  job's first failure, 60 s after its second), which is deliberate: it
  stops a struggling provider from being hammered.
- Per-chunk checkpoints mean a retried redaction only re-sends the failed
  chunks. The benchmark doesn't measure how much that saves.

### What would move the bottleneck

1. **More slots or processes:** linear until the provider's rate limit. With
   a real model, the next ceiling is the API quota, not this code.
2. **Fewer model calls in sequence per document:**
   - structure from the redacted chunks in parallel, or
   - one call that both redacts and structures short documents.
3. **A faster or smaller model for redaction:** latency × calls is the whole
   budget.
4. **Rate-aware scheduling under 429s:** honour `Retry-After`, and use a
   shared token bucket so workers slow down together instead of each
   backing off alone (Step 16).
5. **Spread CPU work across processes** (2×4 rather than 1×8) once per-call
   latency drops and CPU starts to matter.

### Caveats

- One run per configuration: no error bars. Differences of a few docs/min
  are within noise.
- In this run each configuration used a **different random document mix**
  (10 to 24 of 200 documents ended in review). The script has since been
  fixed so every configuration processes the same documents. Re-run it for
  a like-for-like comparison.
- Storage downloads were simulated, and embedding (which runs on approval)
  is not part of the pipeline being timed.
- Simulated latency is constant. Real model latency varies and has a long
  tail, which would widen p95 and p99.

## "Ask the library" semantic cache: real embeddings, **simulated LLM**

> Answer generation and verification are simulated (FakeLLM, 2,000 ms per
> call). Embeddings are real (`gemini-embedding-001`). Measured 2026-12-11,
> one run.

**Workload:** the RAG eval library, as a signed-in reader, 19 topics:
- A: the first question of each topic;
- B: a paraphrase of it;
- C: the topic's *other* question, which must not reuse A's answer;
- D: A again, word for word.

Threshold: 0.95 (the default).

Command (from `agent-service/`):
`.\.venv\Scripts\python scriptsenchmark\library_cache_bench.py`.
Raw results: `scripts/benchmark/results/library_cache_bench.json`.

| phase | questions | cache hit rate | median time | model calls |
|---|---|---|---|---|
| A first questions | 19 | 0% | 4.045 s | 38 |
| B paraphrases | 19 | 63% | 0.014 s | 14 |
| C same topic, different question | 19 | 0% | 4.043 s | 38 |
| D exact repeats | 19 | 100% | 0.008 s | 0 |

A hit skips both model calls (draft + verification). Here that was about
4 s → about 0.01 s, because the simulated latency is 2 s per call.

**Choosing the threshold (same embeddings):**

| similarity threshold | paraphrases that hit | false hits (same topic, different question) |
|---|---|---|
| 0.85 | 19/19 | 0/19 |
| 0.90 | 18/19 | 0/19 |
| 0.92 | 17/19 | 0/19 |
| 0.94 | 16/19 | 0/19 |
| 0.95 | 12/19 | 0/19 |
| 0.96 | 9/19 | 0/19 |
| 0.98 | 2/19 | 0/19 |

- **Paraphrases:** similarity to their original was at least 0.896
  (median 0.960).
- **Other questions on the same topic:** similarity to the best cached
  question was at most 0.839 (median 0.730).

On this set, any threshold between about 0.85 and 0.89 separates them
perfectly. The default stays at a conservative 0.95, which hit 63% of
paraphrases with no false hits, because a false hit serves a *wrong*
answer. 19 synthetic pairs are too few to justify lowering it; this is the
experiment to repeat on real question logs.
