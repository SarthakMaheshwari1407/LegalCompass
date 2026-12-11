# Learning Log

One entry per task. Read these before an interview.

## 2026-12-11 — Step 1: Understand the codebase

**What changed:** Added `docs/ONBOARDING.md` (architecture diagram, three
request flows, authorization model, table of every API route, known
problems). No application code changed.

**Concepts used:** Row Level Security (RLS), `SECURITY DEFINER` functions,
privilege-guard triggers, service-role key vs anon key, internal API key
between services, synchronous vs asynchronous processing.

**Why this design:** You can't safely change a system you can't explain. The
most important finding is *where trust lives*: the web app talks to Postgres
with the user's own session (so RLS protects data), while agent-service uses
the service-role key (so RLS is bypassed and access must be re-checked in
Python, in `access.py`).

**Alternatives considered:** Reading only the README — rejected, because the
README, SETUP.md and ARCHITECTURE_1.md no longer match the code (for example
they say every AI route checks the session; most don't).

**Likely interview questions:**
1. *What is RLS and why isn't it enough on its own here?*
   RLS is a Postgres feature that filters rows per user using policies. It
   doesn't apply to connections using the service-role key (agent-service), and
   it decides which rows you may change, not which columns — so this project
   also needs triggers that stop users changing their own `role` or `verified`
   flag.
2. *Why are helpers like `is_admin()` marked `SECURITY DEFINER`?*
   They run with the function owner's privileges, so a policy on one table can
   read `profiles` without being blocked by — or recursing into — the
   `profiles` policies. They pin `search_path = public` so a caller can't
   hijack them with a same-named object in another schema.
3. *What was the most serious bug you found?*
   `getViewer()` trusted an unsigned, JavaScript-readable cookie containing the
   user's role, so anyone could set `role: "admin"` and pass the admin API
   checks. The fix is to only trust the server-verified Supabase session.

## 2026-12-11 — Step 2: Run everything locally

**What changed:** The whole stack now runs on one laptop: local Supabase in
Docker (`npx supabase start`), agent-service on :8000, the public portal on
:3000 and the admin portal on :3001. `.env.example` files point at the local
stack, `seed.py` reads the same env files as agent-service, and
`docs/LOCAL_SETUP.md` has the exact PowerShell commands. Verified with
`/health`, a reader login showing seeded posts, and an admin login showing the
moderation queue.

**Concepts used:** database migrations (ordered, append-only schema changes),
`supabase db reset` (rebuild from migrations + seed), service-role key vs
publishable key, environment-based configuration, shared-secret
service-to-service auth.

**Why this design:** A local stack means experiments can't damage shared data
and anyone can rebuild the exact same database from Git in one command. The
migrations already applied cleanly in order, so no reordering was needed;
`schema.sql` stays as a readable copy of the end state.

**Alternatives considered:** Developing against the hosted hackathon
Supabase project (forbidden: shared data, real partner material) or a plain
Postgres container (would lose Supabase Auth, Storage and the
`auth.uid()` functions that the RLS policies depend on).

**Likely interview questions:**
1. *Why migrations instead of editing one schema file?*
   Migrations are an ordered history: each environment knows which ones it
   has applied and only runs the new ones, so production can be upgraded
   without dropping data. One big file only works for brand-new databases.
2. *Why do web and agent-service use different Supabase keys?*
   The web app uses the publishable key plus the user's session, so RLS
   protects every query. agent-service uses the secret (service-role) key
   because it must do things no user may do (e.g. write redaction results);
   that key bypasses RLS, so it must never reach the browser.
3. *How does agent-service know a request really comes from the web app?*
   Both share a random `INTERNAL_API_KEY`; agent-service compares the
   `X-Internal-Key` header with `secrets.compare_digest` (constant-time, so
   the comparison time doesn't leak how many characters matched).

## 2026-12-11 — Step 3: Remove the mock data store

**What changed:** Deleted `web/lib/data/store.ts` (an in-memory
`globalThis` object), `mockData.ts` and `discussionSeeds.ts`. Every API route
and page now reads and writes Supabase with the user's own session, so RLS
decides what each person may see and do. Comments, comment votes, pins and
ratings are stored in their tables (votes were only in browser
`localStorage` before). Routes check the `{ error }` that supabase-js
returns instead of reporting success after a rejected write. AI routes return
a clear 503/502 instead of canned "AI" answers, and the fake global AI chat
was removed. The `otr_session` demo cookie is gone — identity comes only from
the Supabase session. Demo discussions and peer reviews moved into
`supabase/seed.py`, posted by the seeded organizations instead of invented
people.

**Concepts used:** single source of truth, Row Level Security as the
authorization layer, optimistic UI with rollback, idempotent writes
(`upsert` on a primary key; explicit `pinned: true/false` instead of
"toggle"), PostgREST resource embedding and FK disambiguation.

**Why this design:** In-memory state is lost on restart, differs between
server instances, is shared by all users, and bypasses RLS. The fallbacks
also *hid real bugs*: two PostgREST queries (`comments → profiles`,
`verification_requests → profiles`) had always failed with `PGRST201`
("more than one relationship found") because each table links to `profiles`
twice — the UI silently showed mock rows instead. Removing the fallbacks
made the errors visible in the logs, and naming the foreign key
(`profiles!comments_author_id_fkey`) fixed them.

**Alternatives considered:** Keeping a "demo mode" without Supabase (it is
what made the forgeable admin cookie possible, and the local Supabase stack
from Step 2 makes it unnecessary); keeping AI fallbacks (they presented
templated text as AI output — misleading in a legal-aid product).

**Likely interview questions:**
1. *Why is "it returned 200" not enough after a Supabase write?*
   supabase-js doesn't throw on database errors; it returns `{ data, error }`.
   An RLS refusal on insert comes back as `error.code = "42501"`, and an
   UPDATE that RLS filters out simply affects 0 rows. So every write checks
   `error` and, for updates, that a row actually came back.
2. *Why set the pin state explicitly instead of toggling it?*
   A toggle isn't idempotent: a double-click or a retried request flips it
   back. `{ pinned: true }` sent twice has the same effect as once.
3. *What is optimistic UI and what must you do when it fails?*
   You update the screen before the server confirms, so it feels instant;
   if the request fails you roll back to the previous value and show an
   error, otherwise the screen lies about what was saved.

## 2026-12-11 — Step 4: Fix authorization bugs

**What changed:**
- `agent-service/app/services/access.py`: `load_owned_submission` now takes
  `requester_id` and only returns the submission to its owner or an admin
  (others get the same 404 as a missing id). Access rules are now a pure
  function, `can_see_post(post, requester)`, used by single-post loading and
  by similar-cases, which previously returned registered/verified-only posts
  to anyone. Anonymous posts never reveal their organization (similar-cases,
  the RAG context, `GET /api/posts/[id]`, `/api/search`).
- Migration `20261211000000_authz_hardening.sql`: `reviewed_by`/`reviewed_at`
  on raw submissions; INSERT guard triggers (an org can't insert itself as
  verified, or insert a pre-"cleared" submission, or point `storage_path`
  outside its own folder); only verified orgs may insert raw submissions;
  post revisions only on your own post; changing `is_anonymous` returns an
  approved post to moderation; and a rate-limit table + `check_rate_limit`.
- Every `/api/agent/*` route requires sign-in and passes the rate limit
  (default 20 requests/minute/user, `AGENT_RATE_LIMIT_PER_MINUTE`), returning
  429 with `Retry-After`.
- Admin "clear" records who and when, and only applies to submissions in
  `needs_manual_review`.

**Concepts used:** defense in depth, row-level vs column-level authorization,
BEFORE INSERT triggers, `SECURITY DEFINER` functions, fixed-window rate
limiting, atomic upsert (`INSERT … ON CONFLICT DO UPDATE`), fail-closed,
IDOR (insecure direct object reference).

**Why this design:** agent-service uses the service-role key, so RLS can't
protect it — it must re-check ownership and visibility itself instead of
trusting the web app (otherwise anyone who gets the internal key can act on
any submission). The rate limit lives in Postgres because an in-memory
counter would be per server instance: with 3 instances a user would get 3×
the limit. The counter is updated with one atomic statement, so two
simultaneous requests can't both read 19 and both write 20. If the check
itself fails, the route refuses (fail closed) — better a brief outage than
unmetered LLM spend.

**Alternatives considered:** Redis token bucket (more precise and cheaper per
request; planned for Step 16 together with per-org budgets); rate limiting
in agent-service (but the web app is where we know the real user); checking
anonymity only in the UI (the JSON APIs would still leak it).

**Likely interview questions:**
1. *What is an IDOR and where did this project have one?*
   Insecure Direct Object Reference: the server acts on an id from the
   request without checking the caller owns it. `load_owned_submission`
   loaded any submission id it was given; now it checks owner-or-admin.
2. *Why does a fixed-window rate limiter need an atomic increment?*
   Read-then-write lets two concurrent requests both see the old count and
   both pass. `INSERT … ON CONFLICT DO UPDATE SET n = n + 1 RETURNING n`
   locks the row, so each request gets a distinct count.
3. *Fixed window vs token bucket?*
   A fixed window can allow a burst of 2× the limit across a window boundary
   (end of one minute + start of the next); a token bucket refills
   continuously and smooths bursts, but needs more state per user.

## 2026-12-11 — Step 4b: Make vector search actually work

**What changed:** Embeddings now use Gemini (`gemini-embedding-001`, asked
for 1536 dimensions so they fit the existing `vector(1536)` column — no
column change needed). The model and size are defined once in
`agent-service/app/config.py`; the live service, `backfill_embeddings.py` and
`seed.py` all go through `app.services.embeddings`. Posts are embedded as
`RETRIEVAL_DOCUMENT`, search queries as `RETRIEVAL_QUERY`. The ivfflat index
was replaced with HNSW. The lexical fallback now ORs query terms instead of
requiring all of them. `retrieval_mode` is logged on every search. The OpenAI
dependency was removed. First pytest tests (fake embeddings + fake database).

**Concepts used:** embeddings and cosine similarity, approximate nearest
neighbour (ANN) indexes, ivfflat vs HNSW, Matryoshka embeddings (shortening a
vector while keeping it useful), asymmetric retrieval (query vs document task
types), full-text search (`tsvector`, `tsquery`, `ts_rank`), dependency
injection with fakes in tests.

**Why this design:** Vector search silently never ran (no OpenAI key), so
Similar Cases was only ever keyword matching. Gemini was already our LLM
provider, so one key covers both. Keeping model + dimension in one place
matters because mixing models doesn't error — it just returns wrong
neighbours.

*Why ivfflat on an empty table is bad:* ivfflat splits vectors into `lists`
clusters using the rows present when the index is built (k-means). Built on
an empty table, the cluster centres don't reflect the real data, so queries
probe the wrong clusters and miss true neighbours (low recall) until the
index is rebuilt. *When to use which:* HNSW (a layered "small-world" graph)
gives better recall/latency, handles inserts incrementally and needs no
training step, at the cost of more memory and slower builds. ivfflat builds
faster and uses less memory, and is fine for large, mostly static data where
you build the index after loading and tune `lists`/`probes`.

**Alternatives considered:** Keeping OpenAI embeddings (second paid
provider and key); `gemini-embedding-2` (newer, multimodal — we only embed
text, and the GA text model is the safer default); widening the column to
3072 dimensions (bigger index, little gain at this size).

**Likely interview questions:**
1. *What is HNSW and why is it fast?*
   A multi-layer graph: upper layers have few long-range links for big jumps,
   lower layers have many short links for precise search. A query greedily
   walks from the top layer down, visiting a tiny fraction of the vectors.
2. *Why embed queries and documents with different task types?*
   Queries are short questions, documents are longer answers. Asymmetric
   embeddings are trained so a question lands near the text that answers it,
   not near other questions.
3. *How do you test retrieval code without calling the API?*
   Replace the embedding function and the database client with fakes
   (monkeypatch), then assert which path ran: vector when a vector exists,
   lexical when the embedding call fails or no post has a vector.

## 2026-12-11 — Step 5: Test setup, FakeLLM, RLS tests and CI

**What changed:** Added a FakeLLM provider (`AI_PROVIDER=fake`) with
configurable latency, failure rate and error types; unit tests for redaction
chunking and risk aggregation; 31 RLS tests that impersonate each role
against the local Postgres; a GitHub Actions workflow that runs lint,
type-check and all tests on every PR; test docs in `docs/LOCAL_SETUP.md`.
60 Python tests in total.

**Concepts used:** test double / fake behind an interface, fault injection,
seeded randomness for repeatable tests, Postgres role switching
(`set local role`) and JWT claims (`request.jwt.claims`), transaction
rollback for test isolation, savepoints, CI as a merge gate.

**Why this design:**
- *A fake, not a mock library.* Every service imports
  `generate_structured` from `ai_client`, and `ai_client` routes to FakeLLM
  when `AI_PROVIDER=fake`. Services don't know they are being tested, and the
  same switch works for demos and load tests (latency and failures from env
  vars), not just unit tests.
- *Errors look like the real thing.* FakeLLM raises `TimeoutError` or an
  error with `.code` (429/500/400), like google-genai's `APIError`, so the
  retry logic in Step 7 can sort retryable from permanent errors the same
  way for both.
- *Two locks against a real API call in tests.* `conftest.py` sets
  `APP_ENV=test` before the app is imported, which makes `config.py` skip the
  `.env` files entirely, and asserts that no Gemini key is visible.
- *RLS tests impersonate, they don't sign in.* PostgREST runs each request as
  the `authenticated` (or `anon`) role with the JWT claims in a setting that
  `auth.uid()` reads. The tests do exactly that inside a transaction, so they
  exercise the real policies and triggers, and `rollback` cleans up for free.
  Expected refusals run inside a savepoint (`conn.transaction()` nested), so
  one refused statement doesn't abort the whole test transaction.
- *The tests were checked for teeth.* A deliberately leaky policy and a
  disabled guard trigger made the matching assertions fail.

**Alternatives considered:** `unittest.mock.patch` on each service (brittle:
patches import paths, not behaviour); pgTAP for SQL-level tests (another
language and toolchain to learn); signing in as seeded users through
supabase-py (slower, needs the seed, leaves data behind); a plain
`postgres` service container in CI (would lack Supabase's `auth` schema and
roles, so the migrations wouldn't apply).

**Likely interview questions:**
1. *How do you test Row Level Security?*
   Connect as a superuser, then per test `set local role authenticated` and
   set `request.jwt.claims` to the user's id, exactly as PostgREST does. Check
   what that user can select, insert and update, then roll the transaction
   back. Check the tests catch a weakened policy.
2. *Why a fake LLM instead of calling the real model with a small prompt?*
   Real calls cost money, are slow and non-deterministic, and you can't make
   them fail on demand. A fake gives repeatable answers and lets you inject a
   429 or a timeout exactly when you want, which is what retry logic needs.
3. *A test is flaky because of injected random failures. What do you do?*
   Seed the random generator (`FAKE_LLM_SEED`), or for exact behaviour use a
   queued sequence (`fail_next("429", "429")`) instead of a rate.

## 2026-12-11 — Step 6: Job queue schema

**What changed:** New migration `20261211020000_ingestion_job_queue.sql`
(mirrored in `schema.sql`):
- enums `job_status` (queued, running, succeeded, waiting_review, dead) and
  `job_stage` (extract, redact, structure, embed_post);
- table `ingestion_jobs`: one row per stage per submission, with attempts,
  `run_after`, lease columns (`locked_by`, `lease_until`) and `last_error`;
- two partial indexes, an `updated_at` trigger, and a
  `raw_submissions.client_request_id` column, unique per org;
- an AFTER INSERT trigger that enqueues the `extract` job;
- RLS (orgs read their own jobs, admins read all, only the service role
  writes);
- a `submission_progress` view.

18 new database tests (79 in total). No worker yet; that is Step 7, so for
now new uploads get a queued job that nothing picks up.

**Concepts used:** Postgres as a job queue, `SELECT … FOR UPDATE SKIP
LOCKED`, leases, fencing tokens, the dual-write problem, transactional
enqueue, partial indexes, idempotency keys, `security_invoker` views,
defence in depth (RLS *and* revoked grants).

**SKIP LOCKED, explained.** Several workers run the same claim query:

```sql
select id from ingestion_jobs
where status = 'queued' and run_after <= now()
order by run_after
limit 1
for update skip locked;
```

`FOR UPDATE` locks the row it returns until the worker's transaction ends.
Without `SKIP LOCKED`, a second worker reaching the same row would *wait* for
that lock, so workers queue up behind each other. With `SKIP LOCKED` it
simply skips rows another transaction has locked and takes the next one.
N workers each get a different job, with no waiting and no double-claiming.
The worker then marks its job `running` with a lease (`lease_until = now() +
30s`) and commits. The row lock is gone after that commit; from then on the
lease is what says "this job is taken".

**Why the lease, and why fencing.** A row lock only lasts one transaction,
and a worker can't hold a transaction open across a 60-second LLM call. So
ownership is a lease: if the worker crashes, `lease_until` passes and another
worker may reclaim the job. But then the "dead" worker might wake up and try
to finish a job someone else now owns. Fencing stops that: completing a job is
`update … where id = $1 and locked_by = $me and attempts = $my_attempt`. If
the job was reclaimed, `attempts` has moved on, 0 rows match, and the stale
result is thrown away.

**Why the trigger avoids the dual-write problem.** If the API did "insert
submission" and then, separately, "enqueue job", a crash, timeout or deploy
between the two leaves a submission that will never be processed. Doing
the two writes in the other order is no better: you get a job for a
submission that doesn't exist. The AFTER INSERT trigger runs *inside the
same transaction* as the submission insert, so Postgres commits both rows
or neither. A test proves it: a rolled-back upload leaves no job behind.
(A separate message broker would need an "outbox" table to get the same
guarantee; a queue in the same database gets it for free.)

**Why this design:**
- *Partial indexes.* The claim query only touches due, queued jobs, and the
  reaper (the job that reclaims expired leases) only touches running jobs
  with an expired lease. Indexing just those rows keeps the indexes tiny
  even after thousands of finished jobs.
- *`unique (submission_id, stage)`.* A retry updates the existing row
  instead of creating duplicates, and `on conflict do nothing` makes the
  enqueue itself idempotent.
- *`client_request_id`.* The browser sends the same UUID on every retry of
  one upload, so a double-click can't create two submissions or two job
  chains.
- *Writes locked twice.* RLS has no write policies, and insert, update and
  delete are also revoked from anon and authenticated, so a future policy
  added by mistake still can't open writes up.

**Alternatives considered:** Redis/RQ or SQS (another service to run, and
enqueueing would be a dual write without an outbox); `pg_notify` alone
(notifications are lost if no worker is listening, so you still need a
table); advisory locks (they don't survive across transactions and are
harder to inspect than a row with a status); one job row per submission with
a `stage` column that moves forward (it loses the per-stage attempt history
and error).

**Likely interview questions:**
1. *Two workers poll the queue at the same moment. How do you stop them
   taking the same job?*
   `FOR UPDATE SKIP LOCKED`: the first locks the row, the second skips
   locked rows and takes the next one. Then a lease, not the lock, marks
   ownership while the slow work runs.
2. *A worker crashes mid-job. What happens?*
   Its lease expires; the reaper (or the claim query) makes the job
   claimable again, and `attempts` goes up. If the old worker comes back,
   its fenced update matches 0 rows because `attempts` changed.
3. *What is the dual-write problem and how did you avoid it?*
   Writing to two systems (database and queue) without one transaction
   means a crash between them loses or duplicates work. The job is
   inserted by a trigger in the same Postgres transaction as the upload,
   so both commit or neither does.

## 2026-12-11 — Step 7: Worker core + correctness tests

**What changed:** New package `agent-service/app/worker/`:
- `jobs.py` — the queue's SQL: `claim_job`, `complete_job`, `fail_job`,
  `extend_lease`, `release_job`.
- `errors.py` — sorts errors into retryable and permanent, and computes the
  backoff delay.
- `runner.py` — the `Worker` loop: N slots, a heartbeat per job, and
  graceful shutdown.
- `handlers.py` — one handler per stage; stubs until Step 8.
- `__main__.py` — `python -m app.worker`.

It talks to Postgres directly through a `psycopg_pool` connection pool.
`tests/test_worker.py` (27 tests) runs real workers against the local
database: 200 jobs × 8 workers, crash recovery, a zombie worker, heartbeat,
retries, dead jobs and shutdown. 106 Python tests in total.

**Concepts used:** lease vs lock, fencing token, at-least-once processing,
`FOR UPDATE SKIP LOCKED`, exponential backoff with jitter, retryable vs
permanent errors, heartbeats, graceful shutdown, mutation testing (break the
code on purpose to check the tests notice).

**Lease vs lock.** A *lock* (`FOR UPDATE`) belongs to a database transaction
and disappears when it commits. Holding one for the whole job would mean
keeping a transaction open across a 60-second LLM call. That ties up a
connection, blocks vacuum, and if the worker hangs, the lock is held
forever. So the lock is held only for the instant of claiming. What says
"this job is mine" afterwards is a *lease*: `locked_by` + `lease_until`
written into the row. A lease *expires on its own*: if the worker crashes
or hangs, nobody has to notice; after `lease_until` the claim query treats
the job as free again. The heartbeat keeps a healthy worker's lease from
expiring (renew every 60s, lease 180s, so three beats can be missed).

**The fencing token.** Leases can overlap in practice. Worker A pauses (a
long GC, a stalled network). Its lease expires, and B claims the job. Then A
wakes up and tries to save its result. Without a check, A's stale result
would overwrite B's. `attempts` goes up by one on every claim, so it works
as a *fencing token*: every write is
`… where id = $id and locked_by = $me and attempts = $my_attempts and status = 'running'`.
A's token is old, so its update matches 0 rows. And because the result
writer runs in the *same transaction*, A's result is rolled back too
("lost lease, discarding result"). The zombie test proves exactly this.

**At-least-once processing.** A job can *run* more than once (A and B both
ran the handler above), but its result is *committed* at most once per
claim. The system guarantees every job is eventually processed, not that it
is processed exactly once. So handlers must be safe to re-run: no side
effects outside the fenced transaction, or side effects that are harmless
when repeated (idempotent). "Exactly-once" in practice means at-least-once
delivery plus idempotent or fenced writes.

**Why jitter on backoff.** If the provider has a 30-second outage, every job
in flight fails at about the same moment. With plain exponential backoff
they all retry at *exactly* the same moment (15s, 30s, 60s…), and the
synchronised burst can knock the provider over again: the *thundering
herd*. Multiplying the delay by a random factor in [0.5, 1.5] spreads the
retries across a window, so load comes back gradually. The cap (15 min)
keeps a job from backing off for hours.

**Why this design:**
- *One claim statement.* `update … where id = (select … for update skip
  locked limit 1) returning *` is atomic by itself and also reclaims jobs
  whose lease has expired, so no separate "reaper" process is needed.
- *The result writer runs inside complete_job's transaction.* Handlers
  return their result instead of writing it, so "save result + finish job +
  enqueue next stage" is all-or-nothing.
- *Retryable vs permanent.* Retrying a 429, a 5xx or a timeout can succeed;
  retrying a file we can't parse or a 400 never will, so those go straight
  to `dead`. Unknown errors are retried, because `max_attempts` bounds them
  anyway.
- *Shutdown releases instead of abandoning.* On SIGTERM a deploy doesn't
  have to wait for leases to expire: unfinished jobs are handed back at
  once, and the interrupted run doesn't count as an attempt.
- *A dead embed_post job doesn't fail the submission* (a deliberate change
  from the prompt, which said to mark the submission failed for every dead
  job). By then the post exists and is fine; only its vector is missing,
  and Similar Cases falls back to lexical search.

**Tests that can fail.** Three deliberate bugs, each caught by the suite:
- removing `SKIP LOCKED` → the 200-job test sees double claims;
- weakening the fence to `id + status` → the zombie and heartbeat tests
  fail;
- dropping lease reclaim → the crash-recovery test fails.

A rare flaky test turned out to be asyncio firing a timer up to one clock
tick early (1 in 200 sleeps of 50ms took 48.5ms on Windows), in the Step 5
FakeLLM latency test. It now allows that slack.

**Alternatives considered:** Celery/RQ with Redis (another service, and
enqueueing would be a dual write); holding `FOR UPDATE` for the whole job (a
long transaction, and no clean recovery if the worker hangs); advisory
locks (they belong to the session, so a hung worker keeps the job forever);
a separate reaper process for expired leases (the claim query already does
it).

**Likely interview questions:**
1. *Why not just lock the row while the job runs?*
   A row lock lives as long as its transaction, so you'd hold a transaction
   open through a slow LLM call. A hung worker would keep the job locked
   forever. A lease is data with an expiry: a crashed worker's job becomes
   claimable again by itself.
2. *What stops a slow worker from overwriting the result of the worker that
   took over its job?*
   A fencing token. `attempts` goes up on every claim, and the completion
   update requires `locked_by` and `attempts` to still match. The stale
   worker's update matches 0 rows, and its result write, in the same
   transaction, is rolled back.
3. *Is your pipeline exactly-once?*
   No: it is at-least-once execution with fenced commits. A handler can
   run twice, but only one run's result is saved, so handlers must not
   cause side effects outside that transaction.

## 2026-12-11 — Step 8: Real pipeline stages

**What changed:** The worker's stub handlers are replaced by real stages in
`agent-service/app/worker/pipeline.py`:
- **extract** downloads the upload and extracts its text. Unsupported, empty
  or too-large files fail permanently.
- **redact** sends at most `REDACTION_CONCURRENCY` chunks to the LLM at
  once, checkpoints every chunk in the new `redaction_chunks` table, and
  then either clears the document (queueing structure) or parks it in
  `waiting_review`.
- **structure** turns cleared text into a *draft* post linked to the
  submission.
- **embed_post** stores the vector of an approved post.

Two triggers enqueue work in the same transaction as the change that causes
it: approving a post queues `embed_post`, and an admin clearing a reviewed
submission queues `structure`. Uploads now return `202 Accepted`. The old
synchronous `/ingest/redact` route is removed: with real worker stages it
would have redacted every upload twice. 129 Python tests (34 new).

**Concepts used:** checkpointing / resumable work, content hashing as a
cache key, bounded concurrency with `asyncio.Semaphore`, `gather(...,
return_exceptions=True)`, the transactional outbox idea (enqueue in the
same transaction via triggers), `202 Accepted` for async work, defence in
depth (structure re-checks that text was cleared).

**Why this design:**
- *Checkpoints per chunk.* A 40-chunk transcript that hits a 429 on chunk 37
  would otherwise re-send all 40 chunks on retry, paying for 36 LLM calls
  again. Each finished chunk is stored under a SHA-256 of its text, so the
  retry re-sends only chunks with no matching checkpoint. Hashing (not just
  the chunk number) means a stored result is reused only for *exactly* the
  same input: if the chunk size changes, every chunk is redone.
- *Checkpoints sit outside the fence, on purpose.* Everything else a stage
  saves goes through the fenced transaction. A checkpoint is written the
  moment a chunk finishes, because surviving a later failure is its whole
  point. That is safe because it is a cache: if a worker that lost its
  lease writes one, it is an equally valid redaction of the same text.
- *Bounded concurrency.* `asyncio.gather` on every chunk at once lets one
  long document fire dozens of simultaneous calls and trip the provider's
  rate limit for every other upload. A semaphore caps it per document.
  `return_exceptions=True` lets the chunks that can succeed finish (and be
  checkpointed) before the failure is reported.
- *Pure decision logic.* `summarise()` (cleared vs manual review) is now a
  pure function of the chunk results, tested without any LLM or database.
- *Triggers for "approve → embed" and "clear → structure".* Same reasoning
  as the upload trigger in Step 6: the follow-up job commits or rolls back
  with the change that caused it, whichever route or script makes the
  change. Only admins and the service role can approve posts or clear
  redactions, so orgs can't use these triggers to skip review (tested).
- *embed_post jobs belong to a post.* Posts written by hand in the editor
  have no upload behind them, so `submission_id` is null for embed jobs, and
  a partial unique index keeps one embed job per post. Re-approval resets
  that row. If a worker is embedding the old text at that moment, the reset
  changes `attempts`, so its fenced completion is rejected and the stale
  vector is discarded.
- *Structure re-checks clearance.* The job should only exist for cleared
  text, but the handler refuses anything not `cleared` anyway: a bug
  elsewhere must not send unredacted text to the model.

**Tested by breaking it.** Ignoring checkpoints (random hashes) makes the
"chunk 3 of 5" test fail; removing the clearance check makes the "refuses
uncleared text" test fail. While doing this, the test safety net from Step 5
fired: the mutation plugin imported the app before `conftest.py` could switch
it to test mode, and the suite refused to start instead of risking a real
LLM call.

**Smoke test on the real stack:** upload through the web API (202) → the
worker downloads the file from local Supabase storage → extract → redact
(FakeLLM) → structure → a draft post linked to the submission; approving it
through the admin API queued `embed_post`.

**Alternatives considered:** keep the synchronous route and only use the
queue for retries (two code paths doing the same job, and still a long
request); one LLM call per document instead of chunks (long transcripts
exceed what the model handles reliably, and one failure loses everything);
checkpoint inside the fenced transaction (then a failure on chunk 37 rolls
back chunks 1–36 too, which defeats the purpose); enqueue embeddings from
the approval API route (misses approvals made any other way: SQL, scripts,
future routes).

**Likely interview questions:**
1. *A long document fails halfway through redaction. What does the retry
   cost?*
   Only the failed chunks. Each finished chunk was checkpointed under a hash
   of its text, so the retry reuses those results and re-sends just the
   chunks without one.
2. *Why is the checkpoint write allowed outside the fenced transaction when
   nothing else is?*
   It's a cache keyed by the input's hash, and any valid redaction of that
   chunk is acceptable, so a duplicate write from a stale worker is
   harmless. The verdict, status and the next job still go through the
   fence.
3. *Why return 202 instead of 200 from the upload endpoint?*
   The work hasn't happened yet. 202 means "accepted for processing"; the
   client follows the submission's status instead of holding a connection
   open for minutes.

## 2026-12-11 — Step 9: Async API + status in the UI

**What changed:**
- **Idempotent uploads.** The upload form generates a `client_request_id`
  once per chosen file and sends it with every attempt.
  `POST /api/agent/ingest` returns `202` for a new upload. A repeated id
  returns `200` with the *first* submission (`duplicate: true`): no second
  row and no second stored file.
- **Status API.** New `GET /api/submissions/[id]/status` returns stage,
  status, attempts and `last_error` from `submission_progress`, plus a
  "phase" for the UI. Only the owning org or an admin gets an answer.
- **Live progress.** The submission page shows a step indicator (Uploaded →
  Extracting → Redacting → (Waiting for review) → Structuring → Draft ready)
  and polls every 2 seconds until nothing more will happen without a person.
- **Web unit tests.** Vitest, with 20 tests, now runs in CI.

**Concepts used:** idempotency keys, check-then-act races, unique constraints
as the real guarantee, HTTP 202 vs 200, polling with a stop condition,
information hiding in errors, pure functions shared by server and client,
test doubles that enforce the real invariant.

**Why this design:**
- *The key comes from the client.* Only the browser knows that two requests
  are "the same click". The server can't tell a retry from a second,
  deliberate upload of the same file. So the browser makes one UUID per
  chosen file and resends it.
- *Check first, but trust only the constraint.* The route first looks for
  an existing row with that key, which makes the usual retry cheap (no
  second file stored). That check alone has a race: two simultaneous
  requests both see "nothing yet" and both continue. The
  `unique (org_id, client_request_id)` constraint from Step 6 settles it:
  the second INSERT fails with `23505`, that request deletes the file it
  just stored, and it returns the winner's submission. A unit test runs
  two uploads concurrently against a fake that enforces the same rule.
- *200 vs 202.* 202 = "accepted, work will happen later". A replay returns
  200 with `duplicate: true` because nothing new was accepted, and the
  client can tell the two apart while handling both the same way.
- *Polling, not websockets.* A 2-second poll of one small JSON endpoint is
  simple, works through every proxy, and is easy to reason about. It stops
  on a resting state: draft ready, failed, or waiting for review, which
  can take an admin days, so polling would just burn requests.
- *Errors are shown only once final.* While a step is retrying,
  `last_error` is internal noise (a 429, a timeout). The org sees it only
  once the job is dead, when it says what to fix; admins always see it.
- *One mapping, two callers.* `describeProgress()` is pure and used both by
  the API and by the page's first render (through `loadSubmissionStatus`),
  so the server-rendered state and the polled state can't disagree.

**Tested by breaking it.** Turning off the `23505` handling makes the
concurrent-upload test fail.

**Smoke test on the running app:**
- the same `client_request_id` twice gave 202, then 200 with the same id,
  one row and one stored file;
- a missing or invalid id gave 422 with a clear message;
- status access: anonymous 401, another org 404, admin 200;
- with the worker on FakeLLM, the status went uploaded → extracting →
  redacting → draft ready, and the page rendered every step done with an
  "Open the draft" link.

**Alternatives considered:**
- server-side dedupe by file hash: wrong, since uploading the same notes
  twice on purpose is allowed, and it still needs a constraint for races;
- an `Idempotency-Key` header with a generic replay cache (more machinery
  for one endpoint);
- websockets or Supabase Realtime for progress (more moving parts, and
  Realtime would need its own RLS-safe channel);
- React Testing Library for the component (kept the new dependencies to
  Vitest only; the logic it renders is tested as pure functions).

**Likely interview questions:**
1. *How do you make an upload endpoint safe to retry?*
   The client sends an idempotency key; the server stores it with a unique
   constraint; a repeat returns the original result. The pre-check is an
   optimisation. The constraint handles the race.
2. *Two identical requests arrive at the same millisecond. Walk me through
   it.*
   Both pass the lookup and both store a file. One INSERT wins; the other
   gets a unique violation, deletes its own file, reads the winner's row
   and returns it with 200.
3. *Why poll instead of pushing updates?*
   For a few-minute background job, polling one cheap endpoint every 2s is
   simpler and more robust than a persistent connection. The important
   detail is stopping on a final or resting state.

## 2026-12-11 — Step 10: Admin queue page + dead-letter queue

**What changed:** The admin `/ingestion-queue` page is rebuilt on the job
table:
- **Stats row:** queued, running, waiting for review, dead, and the age of
  the oldest *due* job.
- **Four tabs**, each its own URL (`?tab=review|active|dead|done`):
  - *Waiting for review*: the redaction report and text, with **Approve**
    (queues structure) or **Reject** with a required reason;
  - *In progress*: worker, lease, due time;
  - *Dead*: last error and attempts, with a **Requeue** button;
  - *Recently completed*: the last 25 jobs.

Database (migration `20261211040000`):
- `requeue_ingestion_job()`, admin only, which records `requeued_by` and
  `requeued_at`;
- a trigger that closes the waiting job when a review is rejected;
- the `ingestion_queue_stats` view.

Worker fix: a dead structure job no longer overwrites a *cleared* redaction
with `failed`.

**Concepts used:** dead-letter queue, operator requeue, SECURITY DEFINER
functions as a narrow write path, audit fields (who/when), queue-health
metrics (backlog age vs. job age), idempotent admin actions (409 on a
second decision), URL-addressable UI state.

**Why this design:**
- *A dead-letter queue instead of retrying forever.* After `max_attempts`,
  or on a permanent error, a job stops and waits for a person. Infinite
  retries hide real problems (a bad file, an expired key) and burn budget.
  The Dead tab makes them visible, and Requeue is the "I fixed the cause,
  try again" button: attempts reset to 0, due now, lease cleared.
- *One narrow write, in the database.* Clients can't write
  `ingestion_jobs` at all (Step 6). Rather than loosen that for admins, the
  one action they need is a `SECURITY DEFINER` function that checks
  `is_admin()` itself, only touches dead jobs, and records who and when.
  The web route checks too, but the database is the boundary that holds
  whichever client calls it. `set search_path` stops a caller from shadowing
  the tables or functions it uses.
- *Rejected stays rejected.* A rejection closes the waiting job as dead
  with "Rejected in review: <reason>", and the requeue function refuses it.
  Re-running the redaction would quietly undo a person's decision.
- *Backlog age, not job age.* "Oldest due job" is measured from
  `run_after`, so a job deliberately backing off before a retry isn't
  counted as backlog. If this number keeps growing, workers are missing or
  too slow: it is the number to alert on.
- *A requeue has to be able to succeed.* While testing requeue I found
  that a dead *structure* job had overwritten the cleared redaction with
  `failed`, and structure refuses uncleared text, so the requeue could
  never have worked. Only extract and redact failures now mark the upload
  failed; the job still records the error.
- *Decisions are compare-and-set.* Approve and reject only update rows still
  in `needs_manual_review`, so a double click or two admins at once get 409
  instead of deciding twice.

**Smoke test on the running admin portal** (three scenarios created in the
local DB):
- both tabs listed the right uploads, with "503 overloaded" and Requeue on
  the dead one;
- approve → `structure` queued; a second approve → 409; a too-short reject
  reason → 422; reject → the job dead with the reason;
- requeue as an org → 403; requeueing the rejected job → 409; requeue →
  queued, attempts 0, `requeued_by` = the admin, upload back to
  `processing`; a second requeue → 409;
- the Dead tab shows "Rejected in review: not requeueable" instead of a
  button.

**Alternatives considered:** letting admins `UPDATE ingestion_jobs` through
an RLS policy (any column, any status; too wide); a separate audit table
for requeues (more than "last requeue" isn't needed yet; Step 14 adds a
general audit log); a client-side tab state (URLs are shareable and survive
a refresh); measuring age from `created_at` (counts retries' backoff as
backlog).

**Likely interview questions:**
1. *What is a dead-letter queue and why have one?*
   Where messages or jobs go once retrying stops making sense. It turns an
   invisible infinite retry loop into a visible list someone can act on,
   and requeue is the explicit "try again" once the cause is fixed.
2. *How do you give admins one specific write on a table nobody may
   write?*
   A SECURITY DEFINER function that checks the role itself, does exactly
   that one change (dead → queued, with who/when), and is granted only to
   authenticated users, instead of a broad RLS update policy.
3. *Which queue metric would you alert on?*
   The age of the oldest due job, plus the dead count. Queue length alone
   can be large and healthy; a growing oldest-due age means jobs are
   waiting and nobody is taking them.

## 2026-12-11 — Step 13: Hybrid redaction + measured accuracy

**What changed:**
- **Deterministic detector** (`app/services/pii_detector.py`): phones,
  Aadhaar (Verhoeff checksum), PAN (holder-type letter), voter IDs, emails,
  FIR and court case numbers, dates of birth, exact ages.
- **Hybrid redaction:** the worker's redact stage now masks the detector's
  hits *before* the LLM sees the text, then re-scans the LLM's output. Any
  hit there is masked and forces manual review.
- **Evaluation:**
  - a seeded generator for 50 synthetic, labelled notes (439 PII spans, 367
    must-keep spans);
  - a span scorer that aligns original and redacted text;
  - an eval runner (regex / llm / hybrid) that caches every model answer;
  - `docs/REDACTION_EVAL.md`.
- **Two bugs found by the eval**, both fixed: a wrong Verhoeff table, and
  literal `\n` in model output.

**Status: partial.** Regex is measured on all 50 notes; regex vs LLM on 33.
Hybrid is *not measured yet*: the free-tier key allows 20 requests per day
per model.

**Concepts used:** precision / recall / F1 per category, leak rate vs
over-redaction, check digits (Verhoeff), defence in depth (deterministic +
probabilistic layers), sequence alignment (difflib) to score free-text
output, evaluation caching, label-policy disagreement, "don't tune to the
test set".

**Why this design:**
- *Deterministic first.* Identifiers with a fixed shape are found the same
  way every time, and masking them before the call means the model never
  receives them. It can't leak what it never saw. The re-check after the
  call catches anything the model rewrote or reintroduced, independent of
  how the model behaves.
- *Checksums cut false positives.* A 12-digit number is only an Aadhaar
  number if its Verhoeff check digit is valid, so amounts and reference
  numbers aren't redacted as IDs. Verhoeff catches every single-digit
  error and every adjacent swap.
- *Labels generated, not hand-written.* The generator records each value's
  character span as it inserts it, so the labels are exact. Seeded, so the
  dataset is reproducible.
- *Score the text, not a self-report.* The model returns text, so the
  scorer aligns original and output word by word and recovers which
  stretches became which placeholder. Its own unit tests cover punctuation,
  wrong categories, deletions and rewording.
- *Measure honestly.* I planted formats the regex doesn't handle ("Crime
  No.", 3-3-4 phones) and did not add patterns after seeing them miss, so
  the numbers stay informative. The partial run is reported as partial,
  with the hybrid row left "not measured yet".

**What the numbers said (33 notes, same for both):**
- regex: 100% precision, 47.5% recall (it can't find names or places);
- LLM: 100% recall with no leaks, 97.8% precision. Every "error" was a
  policy disagreement with my labels (relationship handles; compensation
  amounts), not a miss.

The real wins were the two bugs:
- the Verhoeff table hid about 40% of Aadhaar numbers; the single unit
  test passed by luck;
- 30 of 33 model answers wrote `\n` as text, which would have stored "\n"
  instead of paragraphs for every redacted upload.

**Gotcha worth remembering.** While checking that a new test catches the
Verhoeff bug, I stashed the fix, ran the tests, and popped the stash. The
next run still used the buggy code: Python's bytecode cache is validated by
source mtime (in seconds) and size, the restored file was the same size and
written within the same second, so the stale `.pyc` was trusted. Clearing
`__pycache__` fixed it.

**Alternatives considered:**
- Microsoft Presidio or spaCy NER (heavier dependencies, weak on Indian
  identifiers and names without custom training);
- LLM-only (no guarantee for fixed-format IDs, and the model sees them);
- regex-only (can't find names or places);
- hand-labelling real notes (not allowed: partner data stays out of the
  repo; and slower).

**Likely interview questions:**
1. *How do you know your redaction works?*
   A labelled set and per-category precision and recall, scored by aligning
   the redacted text with the original. Leak rate is the privacy metric,
   over-redaction the usefulness metric. Then report what isn't measured
   yet instead of guessing.
2. *Why both regex and an LLM?*
   Regex is exact and predictable for fixed formats; the LLM handles names,
   places and context. Masking first means the model never sees the
   structured IDs, and a deterministic re-check makes leaks independent of
   model behaviour.
3. *Your LLM scored 100% recall. Ship it?*
   Not on this evidence: 33 synthetic, templated notes from one author.
   The next step is harder cases (OCR noise, Kannada script, spelled-out
   numbers, indirect identifiers) and agreeing the labelling policy for
   relationships and amounts.

## 2026-12-11 — Step 14: Audit log, encryption, retention

**What changed:**
- **Tamper-evident audit log.**
  - `audit_events`, hash-chained and append-only: triggers refuse
    UPDATE/DELETE/TRUNCATE for every role.
  - Events are written by database triggers for review decisions,
    moderation, org verification and requeues; an RPC records admin views of
    redacted text.
  - `scripts/verify_audit_chain.py` recomputes the chain and names any
    broken row.
- **Envelope encryption** of `extracted_text`: a random AES-256-GCM key per
  value, wrapped by a master key that only the worker has, with the
  submission id bound in. A CHECK constraint refuses plaintext.
- **Retention:** a self-scheduling `retention_sweep` job on our own queue
  deletes raw files and wipes extracted text 30 days after clearance, with
  an audit event per purge.
- **Data minimisation:** the admin queue now fetches redacted text one item
  at a time through an audited endpoint.
- Workers now claim only stages they have handlers for.
- 213 Python tests (28 new). Full write-up: `docs/PRIVACY.md`.

**Concepts used:** hash chains (tamper evidence vs. tamper proofing),
append-only enforcement in the database, advisory locks for serial
appends, envelope encryption (DEK/KEK), AEAD with associated data, key
rotation, KMS mapping, data retention and minimisation, self-scheduling
jobs, defence in depth.

**Why this design:**
- *Tamper-evident, not tamper-proof.* A database superuser can always
  disable triggers. The goal is that they can't do it *unnoticed*:
  - each row's hash covers the previous row's hash, so an edit or a
    deletion breaks the chain from that point on;
  - the remaining hole (rewriting the whole chain) is closed by publishing
    the latest hash outside the database.
- *Hash the right text.* The canonical form is length-prefixed fields
  (`5:hello`), so no combination of values can produce the same text as
  another. The timestamp is rendered in UTC so the session's time zone
  can't change it, and jsonb's own normalised text is used for details.
- *Ids in chain order.* If ids came from a default before the lock was
  taken, two concurrent inserts could chain in the opposite order to their
  ids, and verification by id would report a false break. The trigger
  takes the lock *then* assigns the id.
- *Log in the database, not the routes.* Triggers log every change, from
  any route, script or SQL session, with the actor taken from the session.
  The web app can't skip an event or forge one.
- *Envelope encryption.* A key per value means the master key never
  touches the data; rotating it only re-wraps the small data keys; and in
  production the master key is a KMS key that never leaves the KMS. Binding
  the row id as associated data stops ciphertext being swapped between
  rows.
- *Retention on our own queue.* A sweep that queues its successor needs no
  cron, inherits leases and retries, and is visible in the admin queue like
  any other job. Files are deleted before the database update, so a
  half-finished sweep is safely redone.
- *Workers claim only what they can handle.* Needed so test workers don't
  grab the system's sweep, and in production it allows specialised
  workers, e.g. a separate embedding worker.

**Proved on the running stack:**
- an upload's `extracted_text` is stored as `enc:v1:local-1:…`;
- an admin view, a post approval and a retention purge all produced audit
  events;
- the sweep deleted the real file from local storage;
- `verify_audit_chain.py` reported the chain intact (exit 0);
- a plain UPDATE was refused even for the superuser;
- after a superuser disabled the triggers and edited row 2, the script
  reported "event 2: its contents no longer match its hash" (exit 1).

**Alternatives considered:**
- pgcrypto in the database (the key would pass through SQL sessions and
  logs);
- Supabase Vault (keeps the key in the same database it protects);
- pgaudit (logs statements, not business events, and isn't tamper-evident);
- a cron service for retention (another moving part; our queue already has
  leases and retries);
- logging from the web routes (misses changes made any other way, and the
  app could forge events).

**Likely interview questions:**
1. *How does your audit log detect tampering, and what can't it detect?*
   Each row's hash covers the previous row's hash and its own fields, so an
   edit or deletion breaks the chain from that row on. It can't detect a
   full, consistent rewrite of the whole chain, so you anchor the latest
   hash outside the database regularly.
2. *What is envelope encryption and why use it?*
   Encrypt data with a per-item data key, encrypt that key with a master
   key (KEK) held in a KMS. The master key never touches the data,
   rotation re-wraps keys instead of re-encrypting documents, and access
   to the master key is centrally controlled and logged.
3. *How do you guarantee old raw data actually gets deleted?*
   A scheduled sweep on the job queue: it deletes files and wipes the text
   after N days, writes an audit event for each purge, and reschedules
   itself, with retries and visibility from the queue. A test proves a
   31-day-old item is purged and a 5-day-old one is kept.

## 2026-12-11 — Step 12: Pipeline benchmark (simulated LLM)

**What changed:** `agent-service/scripts/benchmark/pipeline_bench.py` runs
the real queue and worker processes against Postgres, with FakeLLM sleeping
2 s per call. For each configuration it:
- enqueues a burst of synthetic documents;
- runs P worker processes × S slots until every document is final;
- reads every timestamp back from the database: throughput, p50/p95/p99
  upload→draft, retries, dead jobs.

Results and analysis are in `docs/BENCHMARKS.md`, clearly labelled as
simulated latency.

**What it measured** (200 docs, 2 s per call):
- 13.8 docs/min on 1 slot, up to 114.1 on 2 processes × 4;
- each configuration reached 82–98% of the theoretical ceiling;
- with 20% of calls returning 429: 40.3 docs/min, p95 186 s (vs 103 s), 128
  retries, zero dead jobs.

**Concepts used:** throughput vs latency, Little's law intuition (a
burst's median latency is about half the drain time), theoretical ceiling
(latency × sequential calls), percentiles, horizontal scaling (processes
vs slots), backoff tail, benchmark hygiene (same workload, labelled
simulation, exact commands, machine specs).

**Why this design:**
- *Simulate only the LLM.* Real model latency is noisy, costs money and is
  rate-limited (Step 13 hit the free-tier quota), so it would hide what the
  benchmark is for: the system around the model. Everything else (Postgres,
  SKIP LOCKED, leases, encryption, the PII detector) is real.
- *Worker processes, not just more coroutines.* Comparing 1×8 with 2×4
  shows whether one Python process is a limit.
- *Measure from the database.* Upload and finish times come from the rows
  themselves, so the measurement doesn't depend on the orchestrator's
  clock or polling interval.
- *Start from a ceiling.* About 4 s of model calls in sequence per
  document gives about 15 docs/min per slot. Comparing measured to ceiling
  turns raw numbers into "how much overhead does our code add" (2–18%).

**What I got wrong, and fixed.** Each configuration used a different random
seed, so the document mix varied between runs (10–24 of 200 went to
review). The comparison still holds roughly, but it isn't like-for-like.
The script now uses one seed for every configuration. The doc says so
rather than presenting the numbers as cleaner than they are.

**Alternatives considered:** Locust or k6 against the HTTP upload endpoint
(measures the web tier, not the pipeline); real Gemini calls (cost, quota,
noise); in-process coroutines only (would miss the multi-process effect);
Poisson arrivals instead of a burst (more realistic latency per upload, but
a burst gives a clean throughput measurement; left as a follow-up).

**Likely interview questions:**
1. *What's the bottleneck in your pipeline?*
   Model latency × calls in sequence per document: about 4 s per document
   per slot, so about 15 docs/min per slot. Our code runs at 82–98% of that
   ceiling. To go faster: more slots up to the provider's rate limit, fewer
   sequential calls per document, or a faster model.
2. *Why does p50 latency look so high?*
   All 200 documents arrived at once, so most of the time is waiting in the
   queue: the median document waits for about half the backlog. Processing
   itself is about 4 s.
3. *What happens when the provider starts returning 429s?*
   Measured with 20% 429s: throughput fell by 65% and the tail grew because
   of exponential backoff with jitter, but no job died and every document
   finished. Checkpoints keep each retry to just the failed chunks. Next
   step: honour Retry-After and share a token bucket across workers.

## 2026-12-11 — Step 11: Metrics + structured logs

**What changed:**
- **JSON logs:** the worker logs one JSON object per line. Every line logged
  inside a job carries `job_id`, `submission_id`/`post_id`, `stage`,
  `attempt` and `worker_id`, and each job ends with a summary line
  (`outcome`, `duration_ms`).
- **Prometheus metrics** on `:9100/metrics`:
  - `jobs_processed_total{stage,outcome}`;
  - `job_duration_seconds{stage}` (histogram);
  - `queue_depth{stage}`;
  - `oldest_queued_job_age_seconds`;
  - `llm_calls_total{outcome}`.
- **Local stack:** `observability/docker-compose.yml` runs Prometheus and
  Grafana, with a provisioned datasource and dashboard.
- **Docs:** `docs/OBSERVABILITY.md`, including suggested alerts.
- 12 new tests (225 Python in total).

**Concepts used:** structured logging, correlation ids via `contextvars`,
the RED/USE ideas (rate, errors, duration; saturation = queue age),
counters vs gauges vs histograms, label cardinality, pull-based scraping,
sampling vs event counting, alerting on symptoms (backlog age) rather than
causes (queue length), provisioning as code.

**Why this design:**
- *Context variables, not passing ids around.* `run_job` sets the job's
  fields once. asyncio copies the context into every task the job creates
  (the handler, its chunk tasks), so a log line deep in the AI client
  carries the job id without any code changes there.
- *Outcomes as a label.* One counter with
  `outcome=succeeded|waiting_review|retry|dead|lost_lease|released|error`
  answers "how are jobs ending?" in one graph, and the label set is small
  and fixed (low cardinality). Ids never become labels; they go in logs.
- *Count LLM calls at the single choke point.* Wrapping `ai_client`'s three
  public functions counts every model call from any feature.
- *Sample the queue.* Queue depth changes because of other processes too
  (web uploads, other workers), so the worker reads it from the database
  every 15 s. Each worker reports the same value, so dashboards use
  `max()`.
- *Alert on how long the oldest due job has waited, not on queue length.*
  A long queue that drains is fine; a due job nobody picks up is the
  symptom that matters.
- *Provisioned dashboards.* The datasource and dashboard are files in the
  repo, so `docker compose up` gives everyone the same view and changes are
  reviewed like code.

**Verified on the running stack:**
- the worker's `/metrics` showed 3 uploads × 3 stages succeeded and 6 LLM
  calls;
- Prometheus reported the target up with the same counts;
- Grafana had the datasource and dashboard, and all 9 panel queries ran
  without errors;
- worker log lines were JSON with the job fields.

**Alternatives considered:**
- OpenTelemetry (traces, metrics and logs in one SDK, but needs a
  collector; worth it once there are several services to trace across);
- `python-json-logger` (a dependency for ~30 lines of formatter);
- pushing metrics to a Pushgateway (for batch jobs; the worker is
  long-running, so pull fits);
- counting queue depth from job events (wrong as soon as another process
  enqueues).

**Likely interview questions:**
1. *How do you correlate logs for one request or job across async code?*
   Put the ids in a context variable at the entry point. asyncio copies the
   context into tasks it spawns, and a logging formatter adds the fields to
   every line, so no function needs an extra parameter.
2. *Counter, gauge or histogram: which for what?*
   Counter for things that only go up (jobs processed, LLM calls; graph
   rate() of them); gauge for a current level (queue depth); histogram for
   distributions (durations, read with histogram_quantile for p95).
3. *What would you alert on for a job queue?*
   The age of the oldest due job (the backlog symptom), any dead jobs, a
   high share of LLM calls rate-limited or failing, and lost leases. Not
   raw queue length.

## 2026-12-11 — Step 15: Ask the whole library, with verified citations

**What changed:**
- **Ask the library** (`/ask`): a question answered from every approved
  insight the viewer may see.
- **Retrieval:** vector + Postgres full-text search, fused with Reciprocal
  Rank Fusion; every candidate is checked with the same visibility rules as
  RLS (`access.can_see_post`).
- **Answering:** the model drafts claims citing `post_id:field` labels.
- **Verification:**
  1. citations must point at excerpts we actually showed;
  2. a second, cheap model call checks each claim against its cited text;
  3. unsupported claims are removed, and if none survive the reader is told
     there's no reliable answer.
- **Guardrails:** someone describing their own emergency gets the DLSA /
  15100 helpline, not case studies; every answer carries a
  not-legal-advice notice.
- **Streaming:** progress events, then the verified claims, as NDJSON.
- **Evaluation:** 20 synthetic insights, 52 questions, `run_rag_eval.py`
  (fake / retrieval-only / real), and a CI test.
- 16 new Python tests and 5 new web tests.

**Concepts used:** hybrid search, Reciprocal Rank Fusion, retrieval-augmented
generation, grounded citations, claim-level verification (LLM-as-judge),
authorisation-aware retrieval, guardrails, NDJSON streaming, recall@k,
planted-error evaluation.

**Why this design:**
- *Why RRF.* Vector scores (cosine) and full-text scores (ts_rank) live on
  different scales; adding them is meaningless. RRF uses only ranks, sum of
  1 / (60 + rank), so it needs no tuning, and a post found by both
  searches rises to the top. Vector search catches paraphrase; full-text
  catches exact names and acronyms (DLSA, POCSO, 1930).
- *Why claims, not free text.* A structured list of claims, each with
  citations, can be checked one by one. Free text with inline [1] markers
  has to be parsed, and unsupported sentences can't be removed cleanly.
- *Two checks, cheapest first.*
  - A citation is valid only if it's a label we showed. That single test
    rejects invented post ids, empty fields and posts the reader can't see,
    with no model call.
  - Then one batched model call judges support for all remaining claims.
  - Anything without a verdict counts as unsupported: fail closed.
- *Why we don't stream raw tokens.* Streaming the model's words would show
  claims before they were checked. The endpoint streams progress while it
  works, then only verified claims. It's slower to first word, but nothing
  unverified is ever shown.
- *Visibility in retrieval.* The service reads with an RLS-bypassing key,
  so it re-applies the RLS rules itself. The members-only insight in the
  eval set proves it never leaks, and a test fails if the check is removed.
- *Guardrail cost asymmetry.* A false positive costs a reader one helpline
  message; a false negative could leave someone in danger reading case
  studies. So the rule is conservative, and the model's own flag is a
  second layer.
- *One flow, two adapters.* The API reads through Supabase REST, the eval
  and CI through psycopg; both run the same SQL functions, so the code the
  eval measures is the code that serves users.

**Measured:**
- real hybrid retrieval: recall@5 1.00 on 44 questions, 0 visibility
  violations, 0 false emergencies;
- scripted model (CI): every planted false claim caught, 0 genuine claims
  removed.

Real answer quality is **not measured yet** (Gemini free-tier quota).

The eval surfaced a real gap: retrieval always returns 5 posts, even for
unrelated questions, so declining relies entirely on the model and the
verifier. A minimum-similarity threshold would be a cheap first filter.

**Alternatives considered:**
- weighted score blending (needs normalisation and tuning);
- a cross-encoder re-ranker (another model to host);
- NLI models for support checking (more setup, weaker on Indian legal-aid
  terms);
- token streaming with after-the-fact retractions (users read the wrong
  claim first);
- logging library questions in `rag_chat_logs` (that table is per-post; not
  added yet).

**Likely interview questions:**
1. *What is Reciprocal Rank Fusion and why use it for hybrid search?*
   Each result list contributes 1 / (k + rank) per item, and the totals
   are sorted. It merges rankings without comparing incompatible scores,
   needs almost no tuning, and rewards documents both searches agree on.
2. *How do you stop a RAG system from inventing things?*
   Answer only from provided excerpts, require a citation on every claim,
   check citations deterministically (they must be excerpts you showed),
   then check support with a second model call, and drop anything
   unsupported. If nothing survives, say so instead of answering. Then
   measure it, e.g. by planting false claims and checking they're caught.
3. *How do you make sure RAG doesn't leak documents a user can't see?*
   Filter by the user's permissions at retrieval time, before anything
   reaches the prompt, with the same rules as the database's row-level
   security, and test it with a document that must never appear.

## 2026-12-11 — Step 16: LLM cost control

**What changed:**
- **Rate limits:** a Redis token bucket per user and per organisation,
  checked atomically by one Lua script. It replaces the Postgres fixed
  window from Step 4 and is enforced in agent-service in front of every AI
  route: 429 with Retry-After, and 503 when Redis is down (fail closed).
- **Token accounting:** every model call records tokens and estimated cost
  in `llm_usage` (org, user, feature, model), via a context variable set by
  the API guard or the worker stage.
- **Monthly budgets:** each organisation has a budget (default $5,
  admin-only). Once it's used, the API answers 402 and the worker stops the
  stage.
- **Admin dashboard:** shows each organisation's spend this month and
  flags the ones over budget.
- **Semantic cache for "Ask the library":** a similar question (cosine ≥
  0.95) in the same visibility scope reuses a verified answer.
  - Cited posts are re-checked for the new asker.
  - A trigger drops answers whose cited posts change.
- **Circuit breaker per model:** after 5 consecutive outage errors the model
  is skipped for 30 s, then one trial call goes through. The fallback model
  is tried first, then a fast "AI temporarily unavailable".
- 38 new tests (279 Python in total).

**Why a Lua script (the race).** A rate limiter is "read the count →
decide → write the new count". As separate commands, two requests can
interleave:
1. A reads 1 token;
2. B reads 1 token;
3. A writes 0 and is allowed;
4. B writes 0 and is allowed.

Two requests got through on one token. Under load this grows without
bound; the test `test_why_it_must_be_one_atomic_script` shows a naive
version letting **more than 10** of 50 concurrent requests through a bucket
of 10.

Redis runs a Lua script as one indivisible step: no other command runs
between its read and its write. The same test against the script allows
**exactly 10**. The script also checks every bucket (user and org) before
taking from any, so a refused request costs nothing, and it reads the time
from Redis itself, so app servers with different clocks agree.

**Concepts used:** token bucket vs fixed window, atomicity and
check-then-act races, Redis Lua scripting, fail-closed, cost attribution
via context, budgets and 402, circuit breaker states
(closed/open/half-open), fallback chains, semantic caching and
embeddings, cache invalidation by dependency, visibility-scoped caches.

**Why this design:**
- *Token bucket over fixed window.* A fixed window allows a double burst at
  the boundary (the last second of one window plus the first of the next);
  a bucket refills smoothly and its capacity is exactly the burst you allow.
- *Enforce where the money is spent.* Every model call goes through
  agent-service, so the limit and the budget live there. The web route
  can't be skipped by some other client, and the web app no longer writes
  to Postgres on every AI request.
- *Attribution by context.* The guard (API) or the stage (worker) sets who
  is paying once; the AI client records every call without any service
  passing ids around.
- *Budgets in the database.* One source of truth (an admin-editable column)
  that both the API and the dashboard read. Orgs can edit their own
  profile row, so the existing guard trigger now also protects the budget
  column (a test proves an org can't raise its own).
- *A cache that can't leak or go stale.*
  - Answers are shared only within a visibility scope.
  - On a hit, each cited post is re-checked for the new asker.
  - A trigger deletes cached answers when a cited post's content or
    visibility changes.
  - "No answer" isn't cached, because tomorrow's post might answer it.
- *The breaker only counts outages.* 429, 5xx, timeouts and dropped
  connections open it; a 400 means our request was wrong and the provider
  is fine.

**Measured:**
- Token bucket against real Redis: 50 concurrent requests, bucket of 10 →
  exactly 10 allowed.
- Cache benchmark (real embeddings, simulated generation): 63% of
  paraphrases hit at 0.95; 0 false hits on same-topic different questions;
  100% of exact repeats hit. A hit takes about 0.01 s instead of about
  4 s (0 model calls instead of 2).
- Paraphrases scored at least 0.896; different questions at most 0.839.
- Through the running app: a limit of 3/min gave 200, 200, 200, then 429
  with Retry-After; an org at a $0 budget got the 402 message; the
  dashboard flagged it.

**Honest caveats:**
- Prices are assumed defaults ($0.30 / $2.50 per million tokens), so
  costs are estimates until set to real prices.
- Embedding calls aren't counted in the budget yet.
- In this data model an organisation is one account, so the per-user and
  per-org buckets coincide for orgs until orgs have several members.
- Breaker state is per process.

**Alternatives considered:**
- keep the Postgres limiter (a write per request, fixed window);
- `INCR` + `EXPIRE` in Redis (atomic, but a fixed window again);
- a Redis transaction with WATCH/MULTI (optimistic retries under
  contention; Lua is simpler);
- a library like `limits` (another dependency for ~30 lines of Lua);
- an exact-match cache (misses every paraphrase);
- a cache shared across scopes (could leak a members-only answer);
- TTL-only cache invalidation (serves stale answers until expiry).

**Likely interview questions:**
1. *Why must a distributed rate limiter be atomic, and how did you do it?*
   Read-decide-write as separate steps races, so concurrent requests all
   see the same count and all pass. A Redis Lua script runs as one atomic
   operation. Proved with a test: the naive version lets more than 10 of
   50 concurrent requests through a bucket of 10; the script lets exactly
   10 through.
2. *What's a circuit breaker and when does it help?*
   After N consecutive failures it stops calling a struggling dependency
   for a cooldown (open), then lets one trial through (half-open) and
   closes on success. It turns slow failures into fast ones, protects the
   provider while it recovers, and pairs with a fallback.
3. *How do you make a semantic cache safe for answers with access control?*
   Partition it by permission scope, re-check permissions for the cited
   sources on every hit, invalidate when a cited source changes, and pick
   the similarity threshold from data: here paraphrases scored ≥ 0.896
   and different questions ≤ 0.839, and the threshold is set
   conservatively above that range.

## 2026-12-11 — Step 17: Search at scale

**What changed:**
- A generator for 100,000 **synthetic** insights, plus a local "hashing"
  embedder (`EMBEDDING_PROVIDER=hashing`), so 100k vectors cost nothing and
  are reproducible.
- An index benchmark comparing an exact scan, ivfflat (lists 100 / 316 /
  1000) and HNSW (m 8 / 16). It reports build time, size, p50/p95 latency and
  tie-aware recall@10 against exact search.
- A retrieval-mode benchmark: lexical vs vector vs hybrid on the Step 15
  eval set with real Gemini embeddings, plus 12 new "hard paraphrases"
  that avoid each insight's key words.
- A k6 load test of `/api/search` and `/api/agent/similar-cases` with 100k
  posts in the real `posts` table, FakeLLM for the re-rank step, and a
  load/unload script.
- docs/SEARCH_BENCHMARKS.md with every number, command and caveat.

**Why:** "we use pgvector" means nothing in an interview without numbers.
This step measures what the index costs, what recall it buys, whether
hybrid beats either half, and where the system falls over.

**What I found:**
- **Indexes.** At 100k rows the exact scan takes 381 ms. The production
  HNSW index (m=16, ef_construction=64) takes 3.4 ms with recall@10 of 0.93
  at the default ef_search=40, and 0.98 at ef_search=200. It is slow to
  build (138 s serially).
- **Retrieval modes.** Lexical search drops to 0.833 recall on the hard
  paraphrases; vector and hybrid stay at 1.0. Hybrid ranks the right post
  slightly lower there, because RRF trusts the wrong lexical hits equally.
- **Load.** Search p95 is over 500 ms even at 1 rps (one request is about
  0.7 s), and throughput tops out at about 4–5 rps. Postgres was at ~570%
  CPU of 6 cores. The cause is `ILIKE '%q%'` on four columns: a sequential
  scan of every row. On top of that, the RLS policies call `auth.uid()` and
  `is_verified_org()` once per row: 343 ms with RLS vs 117 ms without.
  Wrapping them as `(select auth.uid())` gave 434 → 272 ms in a rolled-back
  test.

**Concepts used:**
- approximate nearest neighbour search;
- HNSW (m, ef_construction, ef_search) vs ivfflat (lists, probes);
- recall@k against exact search, and ties;
- feature hashing;
- reciprocal rank fusion, MRR;
- open-model load testing (constant arrival rate) vs closed-model;
- saturation and queueing (latency explodes past capacity);
- EXPLAIN ANALYZE, and RLS cost via initplans.

**Mistakes I hit:**
- Recall plateaued at 0.966 when it should have reached 1.0. Templated
  texts produce exact distance ties, and the index returned equally near
  but different ids. Fixed by making recall tie-aware.
- The planner skipped the ivfflat index at lists=1000. It costs the index
  with the current probes, so probes must be set before checking the plan.
  Indexed runs now set `enable_seqscan = off`.
- The parallel HNSW build crashed: Docker gives Postgres only 64 MB of
  /dev/shm. Builds now run serially.
- Docker volume paths from Git Bash on Windows were mangled (MSYS path
  conversion). The fix was `pwd -W` and `MSYS_NO_PATHCONV=1`.

**Alternatives considered:**
- Real Gemini embeddings for all 100k: about 100k paid calls, and the
  free tier is a few hundred a day.
- A dedicated vector DB: unnecessary, since pgvector answers in 3–5 ms at
  this scale, and the real bottleneck was elsewhere.
- Fixing the search query and the RLS policies in this PR: they change
  search behaviour and security policy, so they need their own reviewed
  PR.

**Likely interview questions:**
1. *HNSW or ivfflat?*
   - HNSW: better latency/recall and no retraining as data grows, but a
     slower build and more memory.
   - ivfflat: builds fast, but its lists go stale and recall depends on
     probes.
   - Measure recall against exact search on your own data.
2. *How did you find the bottleneck?*
   Load until latency explodes, check which process is hot (Postgres at
   570% CPU), then EXPLAIN ANALYZE the hot query as the real role with
   RLS. That showed a sequential scan with per-row policy functions.
3. *Why is p95 already high at low load, and why does it explode past
   ~4 rps?*
   - The per-request service time is already ~0.7 s.
   - Once arrivals exceed capacity, requests queue: latency grows without
     bound and some time out.
   - Fixing the service time (an index instead of a scan) moves the knee.

## 2026-12-11 — Step 18: One-command run + live demo

**What changed:**
- **Production Dockerfiles.**
  - agent-service: one image for the API and the worker. It is
    multi-stage: dependencies are installed into a virtualenv in a build
    stage, and only that and `app/` are copied into a slim image that runs
    as user `app`.
  - web: built once per portal. It uses Next's standalone output and runs
    as user `node`; the images are 328 MB.
- **`docker compose --profile app up -d --build` starts everything:** both
  portals, the API, the worker (its own container), Redis, Prometheus and
  Grafana, each with a health check. Plain `docker compose up -d` still
  starts only Redis, so the host-based workflow is unchanged.
- **Docker networking fix in the web app.**
  - Inside a container, `127.0.0.1` is the container itself, so the server
    gets its own Supabase address (`SUPABASE_INTERNAL_URL`).
  - The session cookie name is pinned to the browser's URL, so server and
    browser still share the same session.
- **Demo mode.**
  - `DEMO_MODE=true` forces FakeLLM and the local embedder in
    agent-service, whatever the env says.
  - Similar cases and text answers say plainly that no model was called.
  - The login pages' one-click demo accounts are now only built into demo
    builds; a private build ships no demo password (checked: 0 files).
- **Deployment.** `docs/DEPLOY.md` and `deploy/` cover one VPS, Caddy for
  HTTPS, and your own Supabase project. A new CI job builds both images and
  checks that they run as non-root users.

**Why:** "it works on my machine" with four terminals isn't a deployable
system. A reviewer should be able to run it with one command, and a
stranger should be able to try the demo without costing anything.

**Concepts used:**
- multi-stage builds;
- non-root containers;
- build-time vs run-time configuration (`NEXT_PUBLIC_*` is compiled in);
- BuildKit build secrets;
- health checks and `depends_on: service_healthy`;
- compose profiles and YAML anchors;
- container networking (`host.docker.internal`);
- reverse proxies with automatic TLS;
- fail-safe defaults.

**Mistakes I hit:**
- Port 3000/3001 were still taken after stopping the dev servers. Killing
  `npm run dev` left its Next.js child process running (an orphan on
  Windows), and it had to be stopped by PID.
- With the Docker worker running, the worker tests timed out. The
  container was claiming the test jobs from the same database, which is
  exactly what a competing consumer does. The tests are fine; the
  instructions now say to stop it first.
- "Ask the library" in demo mode can't give an answer: a placeholder cites
  nothing, so the citation check rejects it. That is the guardrail
  working. I documented it instead of weakening the check for the demo.

**Alternatives considered:**
- Baking the env file into the web image: it would leave secrets in a
  layer. A build secret mounts the file only for the build.
- `network_mode: host`: unreliable on Docker Desktop. An internal URL plus
  a pinned cookie name works everywhere.
- Vercel, Render or Fly.io instead of a VPS (comparison in DEPLOY.md). The
  long-running worker is what tips it to one VPS.
- Hiding the AI key on the demo and relying on that alone. The config-level
  lock also covers someone setting the key by mistake.

**Likely interview questions:**
1. *How do you keep secrets out of Docker images?*
   - `.dockerignore` excludes env files.
   - Values needed at build time come in as BuildKit secrets, which are
     mounted for one `RUN` step and never written to a layer.
   - Run-time secrets come from env files.
   - I checked the built images with grep: no key, no env file.
2. *Why does the worker run as its own process/container?*
   It's a long-running consumer that holds job leases and heartbeats. It
   scales on its own, restarts on its own, and gets a stop grace period so
   in-flight jobs finish; anything unfinished is re-claimed when its lease
   expires.
3. *How do you stop a public demo from running up an AI bill?*
   - Fail-safe configuration: demo mode forces the fake model in code, so
     a mistaken env var can't turn on spending.
   - Rate limits and per-org budgets (Step 16) are the second layer.
   - Private deployments switch it off on purpose.
