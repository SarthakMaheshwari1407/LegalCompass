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
