# LegalCompass — Onboarding

This document explains how the codebase works **today** (as imported from the
Code for Good 2026 hackathon build), including the parts that are broken.
Line references are `file:line` relative to the repo root and were correct when
this was written; later steps of the sprint fix many of the problems listed in
[Known problems](#5-known-problems).

---

## 1. Architecture

LegalCompass has four running pieces:

| Piece | Start command | Port | Role |
|---|---|---|---|
| **web — public/org portal** | `cd web && npm run dev` | 3000 | Next.js 16 pages + API routes for readers and organisations |
| **web — admin portal** | `cd web && npm run dev:admin` | 3001 | Same code, started with `PORTAL_MODE=admin` (`web/scripts/admin-next.mjs`); builds to `.next-admin` so both can run from one checkout |
| **agent-service** | `cd agent-service && uvicorn app.main:app --port 8000` | 8000 | Python FastAPI service. The only process holding the Gemini key and the Supabase **service-role** key |
| **Supabase** | `supabase start` (local) | API 54321, DB 54322, Studio 54323 | Postgres (+ pgvector), Auth, Storage |

```mermaid
flowchart LR
    B[Browser]
    subgraph Next["web (Next.js 16)"]
        P["Public/org portal :3000"]
        A["Admin portal :3001<br/>PORTAL_MODE=admin"]
        API["API routes<br/>web/app/api/*"]
        S[("In-memory StoreAPI<br/>globalThis.__otr_store__")]
    end
    subgraph Agent["agent-service (FastAPI :8000)"]
        R["Routers<br/>/structure /ingest/redact /similar-cases<br/>/applicability /discussion-summary<br/>/rag-query /translate"]
    end
    subgraph SB["Supabase"]
        DB[("Postgres + pgvector<br/>RLS on every table")]
        ST[("Storage<br/>raw-submissions, post-images")]
        AU[Auth]
    end
    G[Gemini API]
    O[OpenAI embeddings<br/>optional]

    B --> P & A
    P & A --> API
    API -- "user session (anon key, RLS applies)" --> DB
    API -- "user session" --> ST
    API -. "reads/writes (demo state)" .-> S
    API -- "POST + X-Internal-Key" --> R
    R -- "service-role key (RLS bypassed)" --> DB
    R -- "service role" --> ST
    R --> G
    R -.-> O
    B -- "cover image upload only" --> ST
    P & A --> AU
```

**How the pieces talk**

- Browser → Next.js: pages and same-origin `/api/*` routes. The only direct
  browser → Supabase call is the post cover-image upload
  (`web/components/posts/OTRSubmissionForm.tsx:258`).
- Next.js → Supabase: always with the **user's cookie session** and the
  publishable/anon key (`web/lib/supabase/server.ts`), so Row Level Security
  applies. The web app never holds the service-role key.
- Next.js → agent-service: `callAgent` / `streamAgent` in
  `web/lib/agent/agentClient.ts` send a POST with header
  `X-Internal-Key: $INTERNAL_API_KEY`. agent-service checks it in
  `verify_internal_key` (`agent-service/app/deps.py:23`) with
  `secrets.compare_digest`; every router except `/health` depends on it.
- agent-service → Supabase: service-role client
  (`agent-service/app/clients/supabase_client.py`), so **RLS does not apply**
  there. That is why agent-service re-implements visibility checks in
  `app/services/access.py`.
- agent-service → LLM: `app/clients/ai_client.py`. Default provider Gemini
  (`GEMINI_MODEL=gemini-3.6-flash`, falls back to `GEMINI_FALLBACK_MODEL` on
  429/5xx). Anthropic is an optional alternative (`AI_PROVIDER=anthropic`).
- Embeddings: OpenAI `text-embedding-3-small` into `posts.embedding vector(1536)`,
  only if `OPENAI_API_KEY` is set (`config.py:62`). Without it, similar-cases
  falls back to lexical search.

**agent-service endpoints**

| Method + path | File | What it does |
|---|---|---|
| GET `/health` | `app/main.py:41` | Config/feature report (no auth) |
| POST `/structure` | `routers/structure.py` | Raw text → structured OTR insight fields (LLM) |
| ~~POST `/ingest/redact`~~ | removed in Step 8 | Replaced by the background worker: `python -m app.worker` (`app/worker/`) |
| POST `/similar-cases` | `routers/similar_cases.py` | Vector / lexical / recent retrieval, then LLM re-rank |
| POST `/applicability` | `routers/applicability.py` | How well a post applies to the reader's situation (LLM) |
| POST `/discussion-summary` | `routers/discussion_summary.py` | Summarise peer reviews + comments of a post (LLM) |
| POST `/rag-query` | `routers/rag_query.py` | Streamed answer about **one** post (LLM) |
| POST `/translate` | `routers/translation.py` | Kannada translation, cached in `post_translations` |

**Environment variables**

- web (`web/.env.example`): `NEXT_PUBLIC_SUPABASE_URL`,
  `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` (or `..._ANON_KEY`),
  `AGENT_SERVICE_URL`, `INTERNAL_API_KEY`, `PORTAL_MODE`, `PUBLIC_APP_URL`,
  `ADMIN_PORTAL_URL`, `ADMIN_PORT`.
- agent-service (`agent-service/.env.example`, read by `app/config.py`, which
  loads root `.env` then `agent-service/.env`): `SUPABASE_URL`,
  `SUPABASE_SERVICE_ROLE_KEY`, `AI_PROVIDER`, `GEMINI_API_KEY`, `GEMINI_MODEL`,
  `GEMINI_FALLBACK_MODEL`, `ANTHROPIC_API_KEY`, `CLAUDE_MODEL`,
  `OPENAI_API_KEY`, `INTERNAL_API_KEY`, plus tuning values
  `RAW_SUBMISSIONS_BUCKET`, `REDACTION_CHUNK_CHARS` (12000),
  `REDACTION_MAX_AUTO_CHUNKS` (3), `MAX_UPLOAD_CHARS` (400000),
  `AGENT_TIMEOUT_SECONDS` (120, Anthropic only). `EMBEDDING_DIMENSIONS` is read
  but never used.

**Portal split.** Next.js 16 uses `web/proxy.ts` (not `middleware.ts`), which
calls `updateSession` in `web/lib/supabase/middleware.ts`. In public mode,
admin pages redirect to the admin portal; in admin mode, everything except
admin pages, `/admin-login` and `/posts/*` redirects to the public portal.
`/api/*` is exempt from both the portal split **and** the auth redirects.

---

## 2. Request flows

### (a) An organisation uploads a raw file

```mermaid
sequenceDiagram
    participant U as Org user
    participant F as RawUploadForm
    participant N as /api/agent/ingest
    participant ST as Storage raw-submissions
    participant DB as Postgres
    participant AG as agent-service /ingest/redact
    participant L as Gemini

    U->>F: choose file
    F->>N: multipart POST (file, source_type)
    N->>DB: is organizations.verified? (user session)
    N->>ST: upload {userId}/{ts}-{uuid}-{name}
    N->>DB: insert raw_submissions (status=processing)
    N->>AG: POST {submission_id} + X-Internal-Key
    AG->>DB: load_owned_submission (service role)
    AG->>ST: download file
    AG->>AG: extract_text (pdf/docx/pptx/txt…)
    AG->>L: redact each ~12k-char chunk (asyncio.gather, all at once)
    AG->>DB: update redacted_text, redaction_report, status
    AG-->>N: RedactionResponse
    N-->>F: result → RedactionReviewPanel
```

1. **Page** `web/app/(main)/submissions/new/page.tsx` — proxy requires role
   `org`; the page also checks `organizations.verified` and lists earlier
   uploads from the `raw_submissions_review` view (which hides `storage_path`
   and `extracted_text`).
2. **UI** `web/components/submissions/RawUploadForm.tsx` — 15 MB client check,
   POSTs multipart `FormData` to `/api/agent/ingest`.
3. **Route** `web/app/api/agent/ingest/route.ts` — `getViewer()`; requires a
   verified org (`:44-56`); validates size (413) and extension (415); uploads
   to storage as the user (storage RLS: first folder must be `auth.uid()`);
   inserts `raw_submissions` with `redaction_status='processing'` (`:148`);
   then calls the agent **synchronously** (`:169`) — the HTTP request stays
   open for the whole LLM redaction.
4. **agent-service** `routers/ingestion.py:redact_submission` — loads the row
   with the service role; returns early if already `cleared` or
   `needs_manual_review`; downloads the file; `extract_text`
   (`services/file_extraction.py`, no OCR, runs inline on the event loop);
   rejects text over `MAX_UPLOAD_CHARS`; `redact_document`
   (`services/redaction.py`) splits into ~12,000-char chunks and sends
   **all chunks to the LLM at once** with `asyncio.gather`.
5. **Status rule** (`redaction.py:155-169`): more than 3 chunks, or worst
   residual risk ≥ medium → `needs_manual_review`; otherwise `cleared`; any
   exception → `failed`. Lifecycle:
   `processing → cleared | needs_manual_review | failed`.
6. Tables touched: storage `raw-submissions`; `raw_submissions` (insert, then
   update); `organizations`/`profiles` (reads).

> **Changed in Steps 6–8: ingestion is now asynchronous.** The synchronous
> `/ingest/redact` call described above is gone. The flow today:

```mermaid
sequenceDiagram
    participant F as RawUploadForm
    participant N as /api/agent/ingest
    participant DB as Postgres
    participant W as Worker (python -m app.worker)
    participant ST as Storage
    participant L as Gemini

    F->>N: multipart POST (file, source_type)
    N->>ST: upload {userId}/…
    N->>DB: insert raw_submissions
    Note over DB: trigger inserts the 'extract' job<br/>in the same transaction
    N-->>F: 202 {submission_id} → /submissions/{id}
    W->>DB: claim job (FOR UPDATE SKIP LOCKED, lease)
    W->>ST: extract: download, extract_text
    W->>DB: save extracted_text + finish job + queue 'redact' (one fenced transaction)
    W->>L: redact: ≤ REDACTION_CONCURRENCY chunks at a time, each checkpointed
    W->>DB: cleared → queue 'structure' · risky/long → job waiting_review
    W->>L: structure: redacted text → StructuredInsight
    W->>DB: insert DRAFT post, link it to the submission
    Note over DB: admin clearing a reviewed submission → trigger queues 'structure'<br/>admin approving a post → trigger queues 'embed_post'
```

Code: `agent-service/app/worker/` (`jobs.py` queue SQL, `runner.py` loop,
`pipeline.py` stage handlers). Tables: `ingestion_jobs`, `redaction_chunks`,
view `submission_progress`. Migrations `20261211020000` and `20261211030000`.

### (b) A reader opens a post and asks the RAG chat a question

1. **Page** `web/app/(main)/posts/[id]/page.tsx` — `getPostById`
   (`web/lib/data/posts.ts:185`) selects `posts` + `organizations` as the
   user (RLS), falling back to the in-memory store; then loads comments, peer
   reviews, feedback, pin state. Renders `PostDetail` and `InsightToolsPanel`
   (applicability, RAG chat, similar cases).
2. **UI** `web/components/posts/PostRAGChat.tsx` — POSTs `{post_id, question}`
   to `/api/agent/rag-query` and appends streamed chunks as they arrive.
   Single-turn: chat history is not sent.
3. **Route** `web/app/api/agent/rag-query/route.ts` — validates with zod,
   **does not check the session**, calls
   `streamAgent("/rag-query", {post_id, question, requester_id: "demo-viewer"})`
   and pipes the stream back. On any error it streams a canned, keyword-based
   answer (not from an LLM).
4. **agent-service** `routers/rag_query.py` — `load_visible_post` mirrors the
   RLS rules (owner, admin, or approved + visibility). `build_post_context`
   (`services/rag_context.py`) loads the post, peer reviews, comments and org
   into one text block — **no retrieval or embeddings; the whole post is the
   context**. The system prompt restricts the answer to that record (≤120
   words). Gemini streams via `generate_content_stream`; afterwards a
   best-effort insert into `rag_chat_logs`.

**Similar cases** (same page, `SimilarCasesList.tsx`, runs when the user
submits): `/api/agent/similar-cases` (no auth) → `services/similarity.py`:
over-fetch candidates by **vector** (`match_posts`, cosine) if an embedding
could be made, else **lexical** (`search_posts_lexical`, `ts_rank`), else most
**recent**; then the LLM re-ranks them and its 0–100 relevance becomes the
displayed similarity. The embedding index is **ivfflat** (`lists=100`,
`supabase/schema.sql:160`). Since `OPENAI_API_KEY` is normally unset, vector
search never actually runs.

### (c) An admin approves a post

1. **Layout** `web/app/(admin)/layout.tsx` requires `getViewer().isAdmin`.
2. **Page** `web/app/(admin)/moderation/page.tsx` lists posts with status
   `pending` / `changes_requested` (RLS `posts_select_admin`); shows mock rows
   if the query is empty or fails.
3. **UI** `web/components/admin/ModerationQueueTable.tsx` → POST
   `/api/admin/moderation` `{id, action, note}`.
4. **Route** `web/app/api/admin/moderation/route.ts` — checks
   `viewer.isAdmin`; **first** updates the in-memory store; then updates
   `posts` (`status='approved'`, `approved_by`, `approved_at`) with the user's
   session. The Supabase `{ error }` is never checked, so the route returns
   `{ok:true}` even if the database rejected the write.
5. The `trg_posts_edit` trigger sees a privileged actor and only bumps
   `updated_at`.
6. **No embedding is created on approval.** `embed_post`
   (`agent-service/app/services/embeddings.py:33`) has no callers; vectors only
   come from `seed.py` or the manual `scripts/backfill_embeddings.py`.

---

## 3. How authorization works

### Roles

- `user_role` enum: `individual`, `org`, `reviewer`, `admin`
  (`supabase/schema.sql:18`; mirrored in `web/lib/auth/roles.ts`).
- `profiles.role` defaults to `individual`. The `handle_new_user` trigger
  always creates new profiles as `individual` (`schema.sql:44`).
- An organisation's id **is** its profile id. `organizations.verified`
  (default false) is set only when an admin approves a verification request
  (`web/app/api/admin/verifications/route.ts`).
- `profiles.reviewer_status` (`pending|verified|rejected`) applies to reviewers.
- Post visibility: `public`, `registered`, `verified_org`, `restricted`.

### Row Level Security (final state, `supabase/schema.sql:563-764`)

RLS is enabled on all 15 tables. Highlights:

| Table | Who can read | Who can write |
|---|---|---|
| `posts` | approved + (public, or registered & signed in, or verified_org & verified org); own org; admin | verified org inserts own posts as draft/pending; own-org updates limited to draft/pending/changes_requested; admin all |
| `raw_submissions` | own org; admin | own org inserts; own updates (column-locked by trigger); admin |
| `comments` | post approved, own org, admin | `org`/`reviewer` role on visible posts; author edits; admin |
| `comment_votes`, `post_feedback`, `pins` | votes: everyone; feedback/pins: own | own, `org`/`reviewer` role only (readers are read-only) |
| `profiles` | self; any `org` profile; admin | self update (guarded by trigger); admin |
| `organizations` | verified, self, admin | self insert/update; admin |
| `verification_requests` | own; admin | own insert; admin update |
| `post_translations` | admin only (clients go through the agent) | service role |

Migrations in `supabase/migrations/` (in order) build this up; `schema.sql`
is the same end state for fresh databases:

1. `20260822000000_initial_schema` — tables, looser first policies
2. `20260822234500_privilege_guards` — role / verified guards
3. `20260823010000_post_moderation_guards` — verified_org tier, status limits
4. `20260823030000_moderation_and_search_fixes` — `is_privileged_actor()`, lexical search, redaction guard, comment visibility
5. `20260823040000_post_images` — `image_url`, `post-images` bucket
6. `20260823050000_reader_organization_boundaries` — readers become read-only
7. `20260823060000_kannada_translations` — `post_translations`
8. `20260823070000_anonymous_participation` — `is_anonymous` columns

### Security-definer helper functions (all `set search_path = public`)

| Function | Returns |
|---|---|
| `is_admin()` | caller's profile role is `admin` |
| `is_verified_org(uuid)` | that organisation is verified |
| `is_verified_reviewer()` | caller is a reviewer with `reviewer_status='verified'` |
| `is_privileged_actor()` | `auth.role()='service_role'` or `is_admin()` |
| `handle_new_user()` | trigger: creates the profile row |
| `increment_post_view(uuid)` | bumps the view counter |

They are `SECURITY DEFINER` so that a policy on table A can look at table B
(e.g. `profiles`) without recursively hitting B's own policies.

### Privilege-guard triggers (BEFORE UPDATE — they silently restore old values)

| Trigger | Table | Blocks non-privileged changes to |
|---|---|---|
| `trg_profiles_privilege_guard` | `profiles` | `role`, `reviewer_status` |
| `trg_organizations_verification_guard` | `organizations` | `verified`, `verified_at` |
| `trg_raw_submissions_redaction_guard` | `raw_submissions` | redaction status/text/report/error, `storage_path`, `extracted_text` |
| `trg_posts_edit` | `posts` | sends an approved post back to `pending` when its content changes |

These guards exist because RLS decides **which rows** you may update, not
**which columns** — a user allowed to update their own profile could
otherwise set `role='admin'`.

### Storage

- `raw-submissions` (private): insert/read only inside your own
  `{auth.uid()}/` folder; admins can read.
- `post-images` (public read): authenticated users write inside their own
  folder.

### agent-service/app/services/access.py

- `load_visible_post(post_id, requester_id)` (`:77`) — re-implements the
  `posts` read policy in Python, because the service role bypasses RLS:
  owner → admin → approved + (public / registered if any requester /
  verified_org if `_is_verified_org`). Hidden and missing posts both return
  404. Used by rag-query, applicability, discussion-summary and translate.
- `load_owned_submission(submission_id)` (`:122`) — despite the name, it
  **does not check the owner**; it loads any submission by id. Only the web
  route checked ownership before calling it.

---

## 4. API routes (web/app/api)

"Session" = Supabase with the user's session (RLS applies).
"Store" = in-memory `StoreAPI` (`web/lib/data/store.ts`).
"Viewer check" = `getViewer()` from `web/lib/auth/session.ts`, which first
trusts the unsigned `otr_session` cookie (see Known problems #1).

| Route | Method | What it does | Who may call (in code) | Data source |
|---|---|---|---|---|
| `/api/admin/ingest` | POST | Approve or reject (with reason) a submission waiting for review (Step 10) | viewer `isAdmin` | Session update; triggers queue structure / close the job |
| `/api/admin/jobs/requeue` | POST | Requeue a dead ingestion job (Step 10) | viewer `isAdmin`, re-checked in `requeue_ingestion_job()` | Session RPC |
| `/api/admin/moderation` | POST | Approve / reject / request changes on a post | viewer `isAdmin` | Store, then Session update (error ignored) |
| `/api/admin/verifications` | POST | Approve/reject an org verification | viewer `isAdmin`; trusts `profileId` etc. from body | Store, then Session updates (error ignored) |
| `/api/agent/applicability` | POST | Applicability score for a post | **none** | agent `/applicability` (`requester_id:"demo-viewer"`); keyword fallback |
| `/api/agent/chat` | POST | Admin "AI chat" | **none** | **Canned answers only** + Store posts; never calls an LLM |
| `/api/agent/discussion-summary` | POST | Summarise discussion | **none** | agent `/discussion-summary`; hard-coded fallback |
| `/api/agent/ingest` | POST | Upload raw material with a `client_request_id`; 202 new, 200 for a repeat (Steps 8–9) | signed-in verified org, rate-limited | Session storage + insert (trigger queues the job) |
| `/api/agent/library-query` | POST | Ask the whole library; streams NDJSON events with verified claims (Step 15) | signed in, rate-limited; agent-service applies visibility per requester | agent `/library-query` |
| `/api/submissions/[id]/status` | GET | Pipeline progress for the submission page's 2s poll (Step 9) | owning org or admin (RLS; others 404) | Session: `submission_progress`, `raw_submissions_review` |
| `/api/agent/rag-query` | POST | Streamed Q&A on one post | **none** | agent `/rag-query`; templated fallback stream |
| `/api/agent/similar-cases` | POST | Similar posts | **none** | agent `/similar-cases`; Store keyword fallback with made-up scores |
| `/api/agent/structure` | POST | Raw text → insight draft | viewer admin or verified org (skipped if env missing) | agent `/structure`; hard-coded fallback |
| `/api/agent/translate` | POST | Kannada translation | **none** | agent `/translate`; preset/fake fallback |
| `/api/auth/login` | POST | Sign in | public | Session `signInWithPassword`; demo accounts if env missing |
| `/api/auth/logout` | POST | Sign out | public | Session |
| `/api/auth/signup` | POST | Create account | public; client chooses `mode` | Session `signUp` + `profiles.upsert`; cookie-only if env missing |
| `/api/comments` | GET | List comments | **none** | **Store only** |
| `/api/comments` | PATCH | Vote on a comment | **none** | **Store only** |
| `/api/comments` | POST | Add comment (or vote) | optional viewer | Store (hard-coded author names), then Session insert |
| `/api/comments` | DELETE | Soft-delete a comment | **none** | Store, then Session update (RLS) |
| `/api/pins` | GET | Pin state / pinned ids | **none** (`"demo-user"` fallback) | **Store only** |
| `/api/pins` | POST, DELETE | Toggle / remove pin | **none** (`"demo-user"` fallback) | Store, then Session if viewer |
| `/api/posts` | POST | Submit insight for moderation | checked only **after** the Store write | Store, then Session insert; fake 201 on failure |
| `/api/posts/[id]` | GET | One post | **none** (RLS) | Session, Store fallback |
| `/api/posts/[id]` | PATCH | Edit a post | **none** (`getViewer` result unused) | Store, then Session update (RLS) |
| `/api/posts/[id]/feedback` | POST, DELETE | Rate a post | **none** (`"demo-user"` fallback) | Store, then Session if viewer |
| `/api/search` | GET | Search posts | **none** (RLS) | Session `ilike`; `MOCK_POSTS` if env missing |
| `/api/verifications` | POST | Apply for org verification | **none** (fake `demo-applicant-*` id) | Session insert; Store fallback |
| `/api/verifications` | GET | Pending verification queue | **none** | Session (RLS); Store fallback |

Files that import the mock layer (`store.ts`, `mockData.ts`,
`discussionSeeds.ts`): `web/lib/data/posts.ts`, `web/lib/data/discussion.ts`,
`web/lib/auth/session.ts`, 12 API routes (all routes above marked "Store",
plus `search`), every admin page (`dashboard`, `knowledge-gaps`, `library`,
`ingestion-queue`, `moderation`, `verifications`, `reports`),
`app/(main)/profile`, `organizations/[id]` and `submissions/[id]`.

---

## 5. Known problems

> **Status:** Step 3 fixed #1, #2, #3, #5, #8, #9, #13–#21 and the lint errors
> in #24 (the in-memory store, mock fallbacks, demo cookie and unchecked
> writes are gone; sections 2–4 above describe the code *before* Step 3).
> Step 4 fixed #4, #6, #7, #10, #11 (each API route checks auth itself)
> and #12. Later steps fix the rest — see `docs/PROGRESS.md`.

### Authentication / authorization

1. **Forgeable admin session.** `getViewer()` (`web/lib/auth/session.ts:24-42`)
   and `getCurrentRole()` (`web/lib/data/auth.ts`) trust an unsigned,
   non-httpOnly JSON cookie `otr_session` before Supabase. Setting
   `otr_session={"id":"x","role":"admin"}` passes every admin API check.
2. **Routes with no auth** that change data: `comments` DELETE / vote,
   `posts/[id]` PATCH, `posts` POST (store write), `pins`, `posts/[id]/feedback`,
   `verifications` POST.
3. **Routes with no auth** that read data: `verifications` GET (admin queue),
   `comments` GET, `posts/[id]` GET, `search` GET.
4. **AI routes with no auth** (anyone can spend the LLM budget):
   `applicability`, `chat`, `discussion-summary`, `rag-query`,
   `similar-cases`, `translate`.
5. **Fake requester id** `"demo-viewer"` sent by applicability,
   discussion-summary, rag-query and translate. `load_visible_post` treats any
   requester as signed in, and since `"demo-viewer"` is not a uuid the profile
   lookup likely errors, so these features probably always fall back to canned
   output.
6. **`load_owned_submission` does not check the owner**
   (`agent-service/app/services/access.py:122`).
7. **Similar cases ignores visibility and anonymity** — `match_posts` and
   `search_posts_lexical` only filter `status='approved'`; org names are
   returned for `is_anonymous` posts.
8. **Auth skipped when Supabase env is missing** — `agent/ingest`,
   `agent/structure` return fake results; `auth/signup` issues a cookie for any
   email; `auth/login` has hard-coded demo accounts.
9. **Signup lets the client choose its role** (`auth/signup/route.ts:29`);
   blocked in practice by the privilege trigger, but the error is ignored.
10. **INSERT is not column-guarded** — guards are UPDATE-only, so
    `organizations_insert_self` allows inserting `verified=true`, and
    `raw_submissions_insert_own` allows setting redaction fields.
11. **The proxy does not protect `/api/*`** — each route must check auth itself.
12. **No rate limiting** on any AI route.

### Mock data and in-memory state

13. `web/lib/data/store.ts` keeps all "demo" state in
    `globalThis.__otr_store__`: lost on restart, not shared between server
    instances, shared between all users, and outside RLS.
14. 11 API routes write to the store **first** and to Supabase second.
    `comments` GET/PATCH and `pins` GET read **only** the store.
15. Fallbacks that return fabricated content when the agent or DB fails:
    applicability, chat (always canned), discussion-summary, rag-query,
    similar-cases (made-up similarity), structure (invented "40%" figure),
    translate (`cached:true`), ingest (fake `pii_count`).
16. DB-error/empty fallbacks to mock data: `lib/data/posts.ts`,
    `lib/data/discussion.ts`, `posts/[id]`, `verifications`, `search`, every
    admin page.
17. Hard-coded names: `"KSLSA Reviewer"` / `"OutLawed Moderator"` /
    `"Legal Contributor"` as comment authors (`comments/route.ts:118-122`);
    every org's posts labelled `"Karnataka State Legal Services Authority (KSLSA)"`
    (`posts/route.ts:40-42`, `posts/new/page.tsx`).

### Silent failures and bugs

18. **No Supabase write in any API route checks `{ error }`** — supabase-js
    does not throw on RLS/SQL errors, so routes report success after a
    rejected write.
19. `admin/verifications/route.ts:47,53` uses `approve` instead of
    `isApproved`, so `{action:"approve"}` records **rejected**.
20. `rag-query/route.ts:124` forwards `post_id` even when the client sent
    `postId`.
21. `agent/structure/route.ts:12` defines a zod schema it never uses.
22. Redaction sends all chunks to the LLM at once (`asyncio.gather`) with no
    concurrency limit, retries, or checkpointing; the upload request blocks for
    the whole redaction.
23. Embeddings: `OPENAI_API_KEY` is unset, so vector search never runs; the
    ivfflat index was built on an empty table; approved posts are never
    embedded.

### Tooling and docs

24. No tests, no CI, empty `agent-service/Dockerfile`. `npm run lint` fails
    on the imported code (27 errors, mostly `react-hooks/error-boundaries` in
    `app/(main)/organizations/[id]/page.tsx` and the admin pages);
    `npx tsc --noEmit` passes.
25. README, SETUP.md and ARCHITECTURE_1.md are partly out of date (e.g. "6
    routes" — there are 7 plus `/health`; references to
    `schema_additions.sql`, `middleware.ts`, `AskInsightChat.tsx`, a
    `.vscode` setup and a direct browser → storage upload that no longer
    exist).

> **Changed in Step 16:** AI rate limits moved from Postgres (`check_rate_limit`,
> removed) to a Redis token bucket in agent-service (`app/services/ai_guard.py`,
> `rate_limit.py`), which also enforces each organisation's monthly AI budget
> (402) and records token usage in `llm_usage`. The web guard only checks sign-in.
