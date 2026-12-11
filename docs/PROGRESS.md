SPRINT MODE: ON

## Done
- Setup — sprint progress tracker — PR #1 — merged 2026-12-11
- Step 1 — Understand the codebase (docs/ONBOARDING.md) — PR #2 — merged 2026-12-11
- Step 2 — Run everything locally (docs/LOCAL_SETUP.md) — PR #3 — merged 2026-12-11
- Step 3 — Remove the mock data store — PR #4 — merged 2026-12-11
- Step 4 — Fix authorization bugs — PR #5 — merged 2026-12-11
- Step 4b — Make vector search actually work — PR #6 — merged 2026-12-11
- Step 5 — Test setup + FakeLLM + RLS tests + CI — PR #7 — merged 2026-12-11
- Step 6 — Job queue: schema — PR #8 — merged 2026-12-11
- Step 7 — Worker core + correctness tests — PR #9 — merged 2026-12-11 (tag v0.1-cleanup-and-queue)
- Step 8 — Real pipeline stages — PR #10 — merged 2026-12-11
- Step 9 — Async API + status in the UI — PR #11 — merged 2026-12-11
- Step 10 — Admin queue page + dead-letter queue — PR #12 — merged 2026-12-11
- Step 13 — Hybrid redaction + measured accuracy — PR #13 — merged 2026-12-11
  (eval PARTIAL; Sarthak chose to merge now and finish the numbers later)
- Step 14 — Audit log, encryption, retention — PR #14 — merged 2026-12-11 (tag v0.3-redaction-and-privacy)
- Step 12 — Benchmark (simulated LLM) — PR #15 — merged 2026-12-11 (tag v0.2-pipeline)
- Step 11 — Metrics + structured logs — PR #16 — merged 2026-12-11
- Step 15 — Ask the library, verified citations — PR #17 — merged 2026-12-11 (eval partial)
- Step 16 — LLM cost control — PR #18 — merged 2026-12-11
- Step 17 — Search at scale benchmark — PR #19 — merged 2026-12-11
- Step 18 — One-command run + live demo — PR #20 — merged 2026-12-11

## In progress
- (none)

## Known issues / decisions to revisit
- Deploy (Step 18): `docker compose --profile app up -d --build` runs everything
  locally (checked end to end). The hosted guide (docs/DEPLOY.md: one VPS +
  Caddy + your own Supabase project) has NOT been run on a real server yet.
  The public demo forces FakeLLM + the hashing embedder (DEMO_MODE), so Ask the
  library answers "no reliable answer" there. The one-click admin account is
  public on a demo; protect it with Caddy basic_auth if that matters.
- Search at scale (Step 17, docs/SEARCH_BENCHMARKS.md): at 100k synthetic posts
  /api/search p95 is over 500 ms even at 1 rps; throughput tops out at ~4-5 rps.
  Bottleneck: Postgres CPU. `ILIKE '%q%'` on 4 columns is a sequential scan, and the posts
  RLS policies call auth.uid()/is_verified_org() per row (343 ms vs 117 ms without RLS).
  Fix in its own PR: full-text search via posts_fts_idx (or pg_trgm) and the
  `(select auth.uid())` policy form (434 -> 272 ms in a rolled-back test); then re-run k6.
- Cost control (Step 16): Redis must run (`docker compose up -d`), or every AI
  route answers 503 (fail closed). LLM prices are ASSUMED defaults; set
  LLM_PRICE_*_PER_MTOK. Embedding calls aren't counted in budgets yet. Cache
  threshold stays 0.95 (benchmark suggests 0.85-0.89 would be safe on synthetic data).
- FOLLOW-UP (Step 15): real-model RAG eval not measured yet (~110 generation calls):
  `run_rag_eval.py --llm real`, then update docs/RAG_EVAL.md. Retrieval is measured.
  Consider a minimum-similarity threshold: retrieval always returns 5 posts, even
  for unrelated questions. Library questions aren't logged (rag_chat_logs is per-post).
- FOLLOW-UP (Step 13): the hybrid redaction eval is not measured yet, and LLM-only
  covers 33/50 notes. The Gemini key is free tier (20 requests/day per model);
  ~67 calls left. Re-run `agent-service/scripts/eval/run_redaction_eval.py` once
  quota allows (the cache resumes), update docs/REDACTION_EVAL.md in a small PR
  (branch docs/redaction-eval-results), then tag `v0.3-redaction-eval`.
- The same free-tier quota is shared with the app's AI features: when it is used
  up, AI routes fail until the daily reset.
- Benchmark (Step 12): run once per config with differing document mixes (script
  since fixed to reuse one seed). Re-run for a like-for-like table; consider a
  Poisson-arrival mode for per-upload latency.
- Privacy (Step 14) gaps, see docs/PRIVACY.md: rejected/failed submissions are
  not purged by retention yet; the worker connects as `postgres` (production
  needs a dedicated role); the audit chain should be anchored outside the DB.
- The worker needs EXTRACTED_TEXT_MASTER_KEY in agent-service/.env (refuses to
  start without it). Losing it makes stored extracted text unreadable.
- Lint and tsc pass as of Step 3 (the 27 imported lint errors are fixed).
- Remaining minor authz notes: `post_feedback_summary` view bypasses RLS
  (exposes counts for unpublished posts).
- `schema.sql` parity with the migrations is still checked by hand. CI builds
  the database from `supabase/migrations/` only, so a migration missing from
  `schema.sql` would not fail CI. Revisit when convenient.
- Embeddings: only approved posts are embedded (seed + backfill script).
  Embedding on approval is wired up in Step 8 (embed_post job).
- Tests: 279 pytest tests + 39 vitest tests. Redis is needed for test_rate_limit.py
  (`docker compose up -d`; CI runs a Redis service).
  Worker tests commit real rows and fail if other queued jobs exist
  (run `supabase db reset` first). RLS tests
  need `supabase start`; locally they skip without it, in CI they fail.
  New tables need RLS tests added to `agent-service/tests/test_rls.py`.
- CI (`.github/workflows/ci.yml`) runs on every PR; the Supabase CLI is
  pinned to 3.6.0. Merge only when it is green.
- Pushing changes to `.github/workflows/` needs the gh token (it has the
  `workflow` scope); push with
  `git -c credential.helper= -c 'credential.helper=!"/c/Program Files/GitHub CLI/gh.exe" auth git-credential' push`.
- Structuring (`/api/agent/structure`) now accepts only text files; PDFs/DOCX
  go through raw uploads (extraction + redaction first).
- `web/next-env.d.ts` is untracked (generated); use `npm run typecheck`
  (`next typegen && tsc --noEmit`), which CI also runs.
- Ingestion is asynchronous: uploads return 202 and the worker
  (`python -m app.worker`) must be running for anything to happen.
  Uploads are idempotent per `client_request_id`; the submission page polls
  `/api/submissions/[id]/status` every 2s (stops on draft ready, failed or
  waiting for review).
- Web unit tests: vitest (`npm test`, runs in CI). The polling
  component itself is not unit-tested (only its pure logic) and was checked
  through the API and server render, not in a real browser.
- Without `GEMINI_API_KEY`, embed jobs end `dead` ("no embedding
  provider"). Step 10's dead-letter Requeue can rerun them once a key is set.
- Pre-existing: a post linked from `raw_submissions.linked_post_id` can't
  be deleted (FK has no `on delete` rule). Decide set null vs cascade.
- Worker deviation from the prompt: a dead `embed_post` job does not mark
  the submission failed (the post exists; only its vector is missing).
  `client_request_id` exists in the DB but the web upload doesn't send it
  yet (wire it up with the async upload flow).
- Full list of security / mock-data problems: docs/ONBOARDING.md section 5.

## Next step
- Sprint complete (Steps 1–18). Remaining follow-ups: real-model evals for
  Steps 13 and 15 (Gemini quota), the search fixes from Step 17, then Prompt C.

Sprint order: 1, 2, 3, 4, 4b, 5, 6, 7, 8, 9, 10, 13, 14, 12, 11, 15, 16, 17, 18
