# LegalCompass Upgrade — Claude Code Prompt Playbook

There are two ways to use this playbook:

- **Sprint (the next 2 days):** paste the 3 prompts in **START HERE** below.
  Claude Code works through the steps by itself, merging each one only when its
  tests pass.
- **Normal mode (after the vacation):** one step per session, you review and
  merge each PR yourself, then run the **"Teach me" prompt** at the bottom.

Steps 1–19 below are the full specification. The sprint prompts point Claude
Code at them, so don't delete them.

---

# START HERE — the 2-day sprint

### Before you start (laptop with GitHub)
1. Replace `CLAUDE.md` (repo root) and `docs/PROMPTS.md` with the new versions
   of these files.
2. Install Docker Desktop, Supabase CLI, GitHub CLI (`gh auth login`), Node 20+,
   Python 3.11+ and Claude Code, if they aren't installed.
3. Open Claude Code inside the `legalcompass` folder.

### Prompt A — fix the first commit (paste once)

```
Fix the git history of this repo. There is exactly one commit on main and nobody
else has cloned it, so rewriting it is safe.

1. Set this repo's local git identity (overriding what is currently set):
   git config user.name "Sarthak"
   git config user.email "PUT-YOUR-GITHUB-EMAIL-HERE"
   Also turn off Claude Code's commit and PR attribution for me on this
   machine: in my user settings file (~/.claude/settings.json, which on Windows
   is %USERPROFILE%\.claude\settings.json), add or merge this key, keeping any
   existing settings:
   "attribution": { "commit": "", "pr": "" }
2. I have replaced CLAUDE.md and docs/PROMPTS.md with new versions. Stage them.
3. Amend the existing commit with --reset-author, using exactly this message and
   NO trailer lines (no Co-Authored-By, no "Generated with"):
   Title: chore: initial import of Code for Good Team 43 codebase
   Body: Imported from the JPMorgan Code for Good 2026 (Team 43) hackathon build
   for Outlawed's On the Record programme. Partner datasets and env files are
   excluded via .gitignore.
4. Show me `git log -1 --format=full` and wait for me to confirm it shows only
   me as author and committer.
5. After I confirm, run: git push --force-with-lease origin main
```

### Prompt B — run the sprint (paste once; it keeps going step by step)

```
Read CLAUDE.md and docs/PROMPTS.md fully before doing anything.

We are starting a 2-day SPRINT. Create docs/PROGRESS.md with "SPRINT MODE: ON"
(format is in CLAUDE.md), commit it on a branch, open a PR and merge it.

Then work through the steps in docs/PROMPTS.md in THIS priority order, one at a
time, treating each step's prompt as your full instructions for that step:

  1, 2, 3, 4, 4b, 5, 6, 7, 8, 9, 10, 13, 14, 12, 11, 15, 16, 17, 18

Ignore the day/week labels in the step headings; they are for normal mode.

For every step:
1. Say in one line which step you are starting.
2. Follow every rule in CLAUDE.md: branch, small commits, all checks, PR with a
   full description, LEARNING_LOG entry, no Co-Authored-By lines.
3. When a step's prompt says "show me a plan and wait for my approval", show
   the plan and continue without waiting unless something in it is risky or
   ambiguous.
4. Merge only if every check and test passes (sprint mode). Then update
   docs/PROGRESS.md and go straight to the next step.
5. Never invent benchmark or evaluation numbers. If a step that produces
   numbers can't run, write "not measured yet" instead.

Stop and ask me only if:
- you need something only I can do (an API key, a login, installing software,
  approving a cost), or
- a step is still failing after 3 genuine attempts. In that case, write what's
  blocking into docs/PROGRESS.md, leave that branch unmerged, and move on to
  the next step that doesn't depend on it.

Do not run the "Teach me" prompt at the bottom of PROMPTS.md: that is for after
the sprint. Do not run Step 19 or the study guide either; I'll ask for those at
the end.
```

**If the session stops** (context full, usage limit, laptop restarted), open a
new Claude Code session and paste:

```
Read CLAUDE.md, docs/PROMPTS.md and docs/PROGRESS.md. Continue the sprint
exactly where docs/PROGRESS.md says it stopped, with the same rules and the same
step order as before: 1, 2, 3, 4, 4b, 5, 6, 7, 8, 9, 10, 13, 14, 12, 11, 15,
16, 17, 18. If a step is "In progress", check its branch first and finish it.
```

### Prompt C — wrap up (paste on your last evening, whatever step you reached)

```
Finish the step you are on if it can be done in about 15 minutes; otherwise
leave it unmerged and record it in docs/PROGRESS.md. Then:

1. Set docs/PROGRESS.md to "SPRINT MODE: OFF".
2. Run Step 19 (README) using only results that actually exist.
3. Create docs/STUDY_GUIDE.md for me to study on my phone during a vacation:
   for every step that was completed, explain in simple words what changed,
   why, the key concepts (with a small example each), the most important
   files, and 5 interview questions WITH model answers. End with the list of
   steps NOT done yet.
4. Commit, push, open a PR and merge it.
5. Run `git tag v0.1-sprint && git push --tags`.
```

---

# Full step specifications

## Step 0 — Setup (already done, kept for reference)

**0.1 Install:** Git, GitHub CLI (`gh`), Node 20+, Python 3.11+, Docker Desktop
(needed for local Supabase), Supabase CLI, Claude Code.

**0.2 Clean the folder before Git ever sees it.** In the unzipped `Team-43` folder:
- Delete `Team-43_Server_Details.txt` (it's the hackathon server address).
- Keep `.env` and `web/.env.local` on your machine, but **change the
  `INTERNAL_API_KEY` value** in both files to a new random string. The old one
  was shared in a zip.
- Do NOT delete `Outlawed_Datasets/`, but it will be kept out of Git (next step).

**0.3 Add these lines to the end of `.gitignore`:**
```
# Never commit
Outlawed_Datasets/
*.pem
*.ppk
*Server_Details*
supabase/.temp/
```

**0.4 Create the repo (PowerShell, inside `Team-43`):**
```
git init
git add .
git status          # CHECK: no .env, no .env.local, no Outlawed_Datasets
git commit -m "chore: initial import of Code for Good Team 43 codebase"
gh auth login
gh repo create legalcompass --private --source . --push
```
Keep the repo **private for now**. Before making it public, check the Code for
Good terms about publishing hackathon code, and ask your teammates.

**0.5 Copy `CLAUDE.md` (the other file I gave you) into the `Team-43` root**, then:
```
git add CLAUDE.md
git commit -m "docs: add CLAUDE.md working rules"
git push
```

### Git habits for all 3 weeks
- Every Claude Code task ends with a pushed branch + a PR (CLAUDE.md forces this).
- **You** merge PRs, after reading them: `gh pr merge --squash --delete-branch`.
- Push at least once every day you work, even if it's a small step. A steady
  commit history looks real; 200 commits on one day looks generated.
- Tag milestones: `git tag v0.1-cleanup`, `v0.2-pipeline`, `v0.3-redaction-eval`,
  then `git push --tags`.

---

## Step 1 — Understand the codebase (Day 1)

```
Read CLAUDE.md first. Do not change any application code in this task.

I am the owner of this repo but I did not write most of it, and I need to be
able to explain it in job interviews. Explore the whole codebase and create
docs/ONBOARDING.md that explains:

1. The architecture: web (Next.js), agent-service (FastAPI), Supabase. Draw it
   as a Mermaid diagram.
2. The request flow, step by step, for: (a) an org uploading a raw file,
   (b) a reader opening a post and asking the RAG chat a question,
   (c) an admin approving a post.
3. How authorization works: RLS policies, the security-definer helper
   functions, the privilege-guard triggers, and agent-service/app/services/access.py.
4. Every API route in web/app/api: what it does, who may call it, and whether it
   reads from Supabase or from the in-memory mock store in web/lib/data/store.ts.
   Put this in a table.
5. A "Known problems" section listing every place that uses mock data,
   in-memory state, or skips authentication.

Also create an empty docs/LEARNING_LOG.md with a title.
Follow the git workflow in CLAUDE.md (branch: docs/onboarding).
```

**After this, read ONBOARDING.md fully. Ask Claude Code questions about anything unclear.**

---

## Step 2 — Run everything locally (Day 1–2)

```
Read CLAUDE.md first.

Set up this project to run fully locally against a LOCAL Supabase stack, never
the remote one.

1. Run `supabase init` if needed and make `supabase start` work.
2. Make sure schema.sql plus all migrations apply cleanly to the local database.
   Prefer converting everything into ordered files in supabase/migrations so that
   `supabase db reset` builds the whole database from scratch. Fix any ordering
   problems.
3. Make supabase/seed.py work against the local database and document the command.
4. Update .env.example and web/.env.example with every variable needed, pointing
   at the local Supabase URLs (no real secrets).
5. Write docs/LOCAL_SETUP.md with exact commands (I'm on Windows, PowerShell)
   to go from a fresh clone to all three processes running.
6. Verify it works: start everything and hit the agent-service /health endpoint.

Follow the git workflow in CLAUDE.md (branch: chore/local-dev).
```

---

## Step 3 — Remove the mock data store (Day 2–3)

```
Read CLAUDE.md and docs/ONBOARDING.md first.

Problem: many API routes read and write web/lib/data/store.ts, an in-memory
globalThis object seeded from mockData.ts. That data is lost on restart, breaks
with more than one server instance, and bypasses Row Level Security.

Goal: the database is the single source of truth.

1. First, show me a plan listing every file that imports StoreAPI, mockData or
   discussionSeeds, and what each will read/write instead. Wait for my approval.
2. Then, one area at a time (posts, comments, votes, pins, feedback, search,
   moderation, verifications, ingestion queue, reports, admin dashboard, profile),
   replace the mock store with real Supabase queries using the user's session
   client (so RLS applies). Commit after each area.
3. Move any useful demo content (posts, discussions) into the seed script so the
   app still looks populated after `supabase db reset` + seeding.
4. Remove the "if Supabase env is missing, return fake data" branches.
5. Delete store.ts, mockData.ts and discussionSeeds.ts once nothing imports them.
6. Remove hardcoded author names like "KSLSA Reviewer"; use the real profile.

Follow the git workflow in CLAUDE.md (branch: fix/remove-mock-store).
```

---

## Step 4 — Fix authorization bugs (Day 3)

```
Read CLAUDE.md first.

Fix these authorization problems:

1. web/app/api/comments/route.ts: POST must require a logged-in user whose role
   is allowed to comment (check what the RLS policies allow). DELETE must
   require auth and only allow the comment's author or an admin.
2. web/app/api/admin/ingest/route.ts: clearing a submission must go through a
   path that the database actually allows for admins, and must record who
   cleared it and when (add reviewed_by / reviewed_at columns via a migration).
3. agent-service/app/services/access.py: load_owned_submission does not check the
   owner. Add a requester_id parameter and enforce owner-or-admin, matching the
   module's own "never trust the upstream check" rule. Update its callers.
4. Search every other API route for the same class of bug (missing auth,
   missing role check, trusting IDs from the request body) and fix them.
   List what you found in the PR.
5. Basic rate limiting on every /api/agent/* route (these call the paid LLM):
   a per-user fixed-window limit (e.g. 20 requests/minute, configurable by env)
   stored in POSTGRES, not in memory, so it still works with several server
   instances. Return 429 with a Retry-After header. (A fuller Redis token bucket
   and per-org budgets come in Step 16.)

Follow the git workflow in CLAUDE.md (branch: fix/authz).
```

---

## Step 4b — Make vector search actually work (Day 4)

```
Read CLAUDE.md first.

Problem: vector search never runs. Embeddings need OPENAI_API_KEY, which is not
set, so similar-cases always falls back to lexical search. Also, the posts
embedding index is ivfflat created on an empty table, which builds poor
clusters.

1. Switch embeddings to the Gemini embeddings API (we already have a Gemini key).
   Check the current Gemini docs for the model name and whether its output
   dimensionality can be set to match our vector(1536) column. If it can't,
   change the column dimension in a migration. The model and dimension must be
   defined in ONE config place used by the service, the backfill script and seed.
2. Replace the ivfflat index with an HNSW index (vector_cosine_ops) in a
   migration. In the LEARNING_LOG, explain why ivfflat built on an empty table
   is bad and when ivfflat vs HNSW is the better choice.
3. Run the backfill script so all seeded posts have embeddings.
4. Add the retrieval mode (vector / lexical / recent) to the API response and
   logs, so we can see which path ran.
5. Tests (with a fake embeddings client): vector path used when embeddings
   exist; lexical fallback when the embedding call fails.

Follow the git workflow in CLAUDE.md (branch: fix/vector-search).
```

---

## Step 5 — Test setup + FakeLLM + RLS tests (Day 4)

```
Read CLAUDE.md first.

Set up testing.

1. agent-service: add pytest + pytest-asyncio. Create a FakeLLM client that
   implements the same interface as app/clients/ai_client.py (generate_structured,
   generate_text, stream_text) with configurable latency, a configurable failure
   rate, and configurable error types (timeout, 429, 500, 400). Make the app use
   it when an env var AI_PROVIDER=fake is set.
2. Write unit tests for redaction.chunk_text and the risk-aggregation logic in
   redact_document (using FakeLLM).
3. RLS tests: write a Python test module that connects to the LOCAL database and,
   for each role (anonymous, reader, unverified org, verified org, admin), checks
   what posts, raw_submissions and comments it can select/insert/update. Include
   at least: a reader cannot see draft posts; org A cannot see org B's
   raw_submissions; an org cannot set its own `verified` flag.
4. Add a GitHub Actions workflow that runs lint, type-check and tests on every PR.
5. Document how to run tests in docs/LOCAL_SETUP.md.

Follow the git workflow in CLAUDE.md (branch: test/setup).
```

---

## Step 6 — Job queue: schema (Day 5)

```
Read CLAUDE.md first. We are building an async ingestion pipeline with a
Postgres-backed job queue. Design rules (do not change them without asking me):

- Queue lives in Postgres, using SELECT ... FOR UPDATE SKIP LOCKED.
- Jobs are created in the SAME transaction as the data they belong to.
- Workers hold a time-limited lease (lease_until), not a permanent lock.
- Job completion is fenced: it only succeeds if locked_by and attempts still match.

This task is ONLY the database part. Create a migration that adds:

1. enum job_status: queued, running, succeeded, waiting_review, dead
2. enum job_stage: extract, redact, structure, embed_post
3. table ingestion_jobs: id (bigint identity), submission_id (fk raw_submissions,
   cascade), post_id (fk posts, cascade, nullable), stage, status, attempts,
   max_attempts (default 5), run_after, locked_by, lease_until, last_error,
   created_at, updated_at, unique(submission_id, stage).
4. Partial indexes: (run_after) where status='queued'; (lease_until) where status='running'.
5. raw_submissions.client_request_id uuid + unique(org_id, client_request_id)
   for idempotent uploads.
6. An AFTER INSERT trigger on raw_submissions that inserts an 'extract' job.
7. RLS on ingestion_jobs: orgs may SELECT jobs of their own submissions, admins
   may SELECT all, nobody but the service role may write.
8. A view submission_progress (security_invoker) that shows, per submission,
   the current stage, status, attempts and last_error.

Add RLS tests for the new table to the test suite.
In the LEARNING_LOG entry, explain SKIP LOCKED and why the trigger avoids the
dual-write problem.

Follow the git workflow in CLAUDE.md (branch: feat/job-queue-schema).
```

---

## Step 7 — Worker core + correctness tests (Day 6–7)

```
Read CLAUDE.md first. The ingestion_jobs table from the previous step exists.

Build the worker core in agent-service/app/worker/. It connects DIRECTLY to
Postgres with psycopg (async), not the Supabase REST client, because it needs
real multi-statement transactions.

1. claim_job(worker_id): one atomic UPDATE ... WHERE id = (SELECT ... FOR UPDATE
   SKIP LOCKED LIMIT 1) RETURNING *. It claims queued jobs whose run_after has
   passed AND running jobs whose lease has expired. Sets status=running,
   locked_by, lease_until = now() + lease, attempts = attempts + 1.
2. complete_job(job, result_writer, next_stage): in ONE transaction, run the
   stage's result write, mark the job succeeded with a fenced UPDATE
   (WHERE id AND locked_by AND attempts AND status='running'), and insert the
   next stage's job. If the fenced UPDATE hits 0 rows, roll back everything and
   log "lost lease, discarding result".
3. fail_job(job, error): classify errors as retryable (timeouts, 429, 5xx,
   connection errors) or permanent (ExtractionError, validation errors, 400s).
   Retryable: status=queued, run_after = now() + min(15s * 2^attempts, 15min)
   * random(0.5, 1.5). Permanent, or attempts >= max_attempts: status=dead.
   Always store last_error. Also mark the raw_submission as failed when dead.
4. A heartbeat task that extends lease_until every 60s while a job runs, and
   cancels the job if the extension hits 0 rows.
5. The worker loop: N concurrent slots (env WORKER_CONCURRENCY), poll with a
   short sleep when idle, graceful shutdown on SIGTERM/SIGINT (stop claiming,
   finish or release current jobs).
6. Entry point: `python -m app.worker`. Stage handlers are stubs for now
   (a registry mapping stage -> async function).

Tests (use a real local Postgres, FakeLLM-style fake handlers):
- 200 jobs, 8 concurrent workers: every job succeeds exactly once.
- Crash recovery: a worker that dies mid-job (simulate by never completing and
  letting the lease expire) — another worker reclaims and completes it.
- Zombie: a handler that sleeps past its lease with heartbeat disabled — its late
  completion is rejected and the job's final result is from the second worker.
- Retry: a handler failing with 429 twice then succeeding ends as succeeded with
  attempts=3; a permanent error ends as dead after 1 attempt.

LEARNING_LOG: explain lease vs lock, the fencing token, at-least-once processing,
and why jitter is added to backoff.

Follow the git workflow in CLAUDE.md (branch: feat/worker-core).
```

**After merging: `git tag v0.1-cleanup-and-queue && git push --tags`**

---

## Step 8 — Real pipeline stages (Week 2, Day 1–2)

```
Read CLAUDE.md first. The worker core exists with stub stage handlers.

Implement the real stage handlers by reusing the existing services:

1. extract: download from storage, extract text (services/file_extraction.py),
   enforce max_upload_chars. Unsupported/empty/too-large files are PERMANENT
   errors. Store extracted_text. Next stage: redact.
2. redact: use services/redaction.py, but:
   - limit concurrent LLM calls per document with asyncio.Semaphore
     (env REDACTION_CONCURRENCY, default 3) instead of an unbounded gather;
   - checkpoint per chunk in a new table redaction_chunks(submission_id,
     chunk_index, chunk_hash, result jsonb) so a retry only redoes chunks that
     have no stored result.
   If the result is cleared -> next stage structure. If needs_manual_review ->
   set the job to waiting_review and do NOT enqueue structure.
3. structure: run services/structuring.py on the redacted text and create a
   DRAFT post linked to the submission (linked_post_id).
4. embed_post: embed an approved post and store the embedding. Enqueue this job
   whenever a post's status changes to approved (trigger or in the approval
   route, in the same transaction).
5. Admin approval of a waiting_review submission enqueues the structure job.

Remove the old synchronous /ingest/redact path once nothing uses it.
Add tests for each handler using FakeLLM, including the checkpoint behaviour
(fail on chunk 3 of 5, retry, assert chunks 1-2 are not re-sent to the LLM).

Follow the git workflow in CLAUDE.md (branch: feat/pipeline-stages).
```

---

## Step 9 — Async API + status in the UI (Week 2, Day 3)

```
Read CLAUDE.md first.

1. POST /api/agent/ingest: upload the file, insert raw_submissions with the
   client_request_id sent by the browser, and return 202 Accepted with the
   submission_id immediately. If the same client_request_id is sent again,
   return the existing submission (idempotent), not a duplicate.
2. RawUploadForm: generate client_request_id once per selected file (reused on
   retry/double-click).
3. GET /api/submissions/[id]/status: returns stage, status, attempts,
   last_error from submission_progress. Only the owning org or an admin.
4. The submission page polls this every 2 seconds and shows a step indicator:
   Uploaded -> Extracting -> Redacting -> (Waiting for review) -> Structuring -> Draft ready.
   Stop polling on a final state.
5. Tests: double POST with the same client_request_id creates one row.

Follow the git workflow in CLAUDE.md (branch: feat/async-ingest-api).
```

---

## Step 10 — Admin queue page + dead-letter queue (Week 2, Day 4)

```
Read CLAUDE.md first.

Rebuild the admin ingestion-queue page on real data:
1. Tabs: Waiting for review, In progress, Dead (failed), Recently completed.
2. Waiting for review: show the redaction report and redacted text; Approve
   (enqueues structure) or Reject (marks failed with a reason).
3. Dead: show last_error and attempts; a Requeue button that resets the job
   (status=queued, attempts=0, run_after=now(), clear lease) — admin only,
   recorded with who/when.
4. A small stats row: queued count, running count, dead count, age of the oldest
   queued job.

Follow the git workflow in CLAUDE.md (branch: feat/admin-queue).
```

---

## Step 11 — Metrics + structured logs (Week 2, Day 5)

```
Read CLAUDE.md first.

Add observability to the worker:
1. Structured JSON logs with job_id, submission_id, stage, attempt, duration_ms.
2. A Prometheus /metrics endpoint on the worker (prometheus_client) with:
   jobs_processed_total{stage,outcome}, job_duration_seconds{stage} (histogram),
   queue_depth{stage}, oldest_queued_job_age_seconds, llm_calls_total{outcome}.
3. A docker-compose.yml that runs Prometheus + Grafana locally with a
   provisioned dashboard for these metrics.
4. Document it in docs/OBSERVABILITY.md.

Follow the git workflow in CLAUDE.md (branch: feat/observability).
```

---

## Step 12 — Benchmark (Week 2, Day 6–7)

```
Read CLAUDE.md first.

Write scripts/benchmark/pipeline_bench.py:
1. Uses AI_PROVIDER=fake with simulated LLM latency (default 2s per call,
   configurable) and an optional failure rate.
2. Enqueues N submissions (default 500) of realistic sizes (generate synthetic
   text — no real data).
3. Runs the worker with concurrency 1, 2, 4, 8 (and 2 worker processes x 4).
4. Measures: total throughput (docs/min), p50/p95/p99 time from upload to
   draft-ready, retries, and dead jobs. Also run once with 20% injected 429s.
5. Writes results to docs/BENCHMARKS.md as a table, clearly labelled
   "simulated LLM latency", with machine specs and exact commands.

Then explain in the PR what the bottleneck is and what would move it.

Follow the git workflow in CLAUDE.md (branch: perf/benchmark).
```

**After merging: `git tag v0.2-pipeline && git push --tags`**

---

## Step 13 — Hybrid redaction + measured accuracy (Week 3, Day 1–3)

```
Read CLAUDE.md first.

Goal: redaction we can MEASURE.

1. Create a labelled evaluation set in scripts/eval/redaction_dataset/:
   40-60 SYNTHETIC session notes in Indian legal-aid style (English, with some
   Kannada/Hindi names and places), with planted PII: names, phone numbers,
   fake Aadhaar/PAN numbers that follow the format, case/FIR numbers, villages,
   dates of birth, emails. Each file has a JSON label listing every PII span
   and category. Also include tricky negatives that must NOT be redacted
   (KSLSA, DLSA, district names, job titles). No real people or real data.
2. Add a deterministic detector layer (regex + checksum validation where
   possible: phone, Aadhaar format, PAN, email, case/FIR patterns) that runs
   BEFORE the LLM, and a post-check that re-scans the LLM output for anything
   the deterministic layer finds; any hit forces needs_manual_review.
3. scripts/eval/run_redaction_eval.py: runs (a) regex only, (b) LLM only,
   (c) hybrid, and reports precision, recall and F1 per category plus
   over-redaction of the negatives. This script may use the real Gemini API;
   cache results to avoid re-spending.
4. Write the results to docs/REDACTION_EVAL.md with a short analysis of
   failure cases.

Follow the git workflow in CLAUDE.md (branch: feat/hybrid-redaction).
```

---

## Step 14 — Audit log, encryption, retention (Week 3, Day 4–5)

```
Read CLAUDE.md first.

1. Tamper-evident audit log: table audit_events(id, at, actor_id, action,
   target_type, target_id, details jsonb, prev_hash, hash) where
   hash = sha256(prev_hash || canonical row data). Insert-only (no UPDATE/DELETE
   for anyone, enforced in the database). Log: submission viewed by admin,
   redaction approved/rejected, post approved/rejected, org verified,
   job requeued. Add a verify_audit_chain script that detects any modified row.
2. Encrypt raw_submissions.extracted_text at rest using envelope encryption:
   a per-row data key encrypted by a master key from env (document how this
   maps to a cloud KMS in production). Only the worker can decrypt.
3. Retention: a scheduled job (use our own job queue) that deletes raw uploads
   from storage and wipes extracted_text N days (env, default 30) after a
   submission is cleared, and writes an audit event.
4. Tests for each: tampering detection, encryption round-trip, retention.

Follow the git workflow in CLAUDE.md (branch: feat/privacy-hardening).
```

**After merging: `git tag v0.3-redaction-and-privacy && git push --tags`**

**End of Phase 1.** Before you pause to build the wallet, run Step 19 (README)
once with the numbers you have so far, so the repo looks finished while you
work on other things. Run Step 19 again at the end of Phase 2.

---

# Phase 2

## Step 15 — Ask the whole library, with verified citations

```
Read CLAUDE.md first.

Today the RAG chat only answers questions about ONE post. Build "Ask the
library": a question answered from ALL approved insights the user may see.

1. Retrieval: hybrid search (vector + Postgres full-text) merged with
   Reciprocal Rank Fusion, top-k chunks, respecting visibility rules (re-use
   access.py rules; never return a post the requester can't see).
2. Answer generation: the model must cite every claim as [post_id:field].
3. Citation verification: after generation, check every citation exists, the
   requester may see it, and the cited text actually supports the claim (a
   second, cheap LLM check). Drop or flag unsupported claims. If nothing
   survives, answer "I couldn't find a reliable answer in the library."
4. Guardrails: no legal advice; for an individual's urgent legal problem, point
   to the DLSA / legal-aid helpline instead.
5. Evaluation: scripts/eval/rag_dataset with 40+ synthetic questions with
   expected source posts. Script reports retrieval recall@5, citation accuracy,
   and the rate of unsupported claims caught. Results to docs/RAG_EVAL.md.
   Run a small FakeLLM version of this in CI.
6. Stream the answer like the existing per-post chat.

Follow the git workflow in CLAUDE.md (branch: feat/library-rag).
```

---

## Step 16 — LLM cost control: budgets, token bucket, semantic cache

```
Read CLAUDE.md first.

1. Add Redis to docker-compose. Replace the Postgres fixed-window limit from
   Step 4 with a Redis token bucket implemented as an atomic Lua script
   (per user AND per org). Explain in LEARNING_LOG why a Lua script is needed
   (race between read and write).
2. Token accounting: record input/output tokens and estimated cost per LLM call
   in a table (org_id, user_id, feature, tokens, cost, at). Per-org monthly
   budget (configurable); when exceeded, AI features return a clear 429/402-style
   error and admins see it on the dashboard.
3. Semantic cache for library questions: embed the question; if a previous
   question from a user with the same visibility scope has cosine similarity
   above a threshold, return the cached answer. Cache invalidates when any
   cited post changes. Measure the hit rate in the benchmark.
4. Circuit breaker around the LLM client: after N consecutive failures, open
   for a cooldown, serve a clear "AI temporarily unavailable" response, then
   half-open to test recovery. Fall back to the configured fallback model first.
5. Tests for each, including concurrent requests against the token bucket.

Follow the git workflow in CLAUDE.md (branch: feat/cost-control).
```

---

## Step 17 — Search at scale benchmark

```
Read CLAUDE.md first.

Goal: honest numbers for search at a scale larger than today's data.

1. scripts/benchmark/generate_insights.py: generate 100,000 synthetic insights
   (varied sectors, districts, problems) with embeddings. Use a cheap/local
   embedding method for bulk data and document that choice; never send 100k
   calls to a paid API without asking me first.
2. Compare: no index vs ivfflat (different lists/probes) vs HNSW (different
   m/ef_search): build time, index size, p50/p95 query latency, and recall@10
   against exact search.
3. Compare lexical vs vector vs hybrid (RRF) retrieval quality on the RAG eval
   questions.
4. k6 load test against the search API and the similar-cases API (with
   FakeLLM for the re-rank step): find the requests/sec where p95 crosses
   500 ms. Note the bottleneck.
5. Results to docs/SEARCH_BENCHMARKS.md with machine specs and exact commands.
   Label all data as synthetic.

Follow the git workflow in CLAUDE.md (branch: perf/search-scale).
```

---

## Step 18 — One-command run + live demo

```
Read CLAUDE.md first.

1. docker-compose.yml that starts web (public + admin), agent-service API,
   the worker, Redis, Prometheus and Grafana against local Supabase, with one
   command. Health checks on every service.
2. Production Dockerfiles (multi-stage, non-root user).
3. A deployment guide in docs/DEPLOY.md for a low-cost host of your choice
   (explain the choice), using MY OWN new Supabase project (not the hackathon
   one). The worker must run as its own long-running process.
4. A demo mode: seeded demo accounts (reader, org, admin) and AI_PROVIDER=fake
   by default on the public demo, so strangers can't spend my Gemini budget.
   Document how to switch a private deployment to the real model.

Follow the git workflow in CLAUDE.md (branch: chore/deploy).
```

---

## Step 19 — README for recruiters (run at end of Phase 1, and again at the end)

```
Read CLAUDE.md, docs/ONBOARDING.md, and every results file that exists in
docs/ (BENCHMARKS.md, REDACTION_EVAL.md, RAG_EVAL.md, SEARCH_BENCHMARKS.md).

Rewrite README.md for a recruiter/interviewer who has 2 minutes:
1. One-line pitch + "Built at JPMorgan Code for Good 2026 with Team 43;
   extended afterwards by Sarthak (solo)" and which parts are post-hackathon work.
2. The problem and the hard constraints (privacy, trust, cost).
3. Architecture diagram (Mermaid) including the job pipeline.
4. "Design decisions & trade-offs" (Postgres queue vs Kafka/Redis, RLS vs app
   checks, lease + fencing, hybrid redaction, HNSW vs ivfflat, and any Phase 2
   decisions that exist).
5. "What broke and how I fixed it" (mock store, sync redaction, auth bugs,
   vector search silently off).
6. Real numbers from the results files only — do not invent any. Leave out any
   section whose results file doesn't exist yet.
7. Quick start (links to LOCAL_SETUP.md) and the live demo link if one exists.

Also write docs/RESUME_BULLETS.md with 3 resume bullet options using only
measured numbers.

Follow the git workflow in CLAUDE.md (branch: docs/readme).
```

**After merging at the end of Phase 2: `git tag v1.0 && git push --tags`**

---

## "Teach me" prompt — AFTER the vacation only (skip it during the sprint)

```
Don't change any code. I just merged the last PR. Teach me what changed
as if I have an interview tomorrow:

1. Walk me through the most important files changed, one at a time, and explain
   the key lines.
2. Explain each concept used (in simple words, with an example).
3. Then quiz me with 5 interview questions about this change, ONE at a time.
   Wait for my answer, grade it, and give me the ideal answer before asking
   the next one.
```

If you can't answer 4 of the 5 questions, don't start the next step yet.
