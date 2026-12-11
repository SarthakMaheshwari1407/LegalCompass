# Local setup (Windows, PowerShell)

From a fresh clone to all three processes running against a **local**
Supabase stack. Never point any of this at the shared hackathon project.

## 0. Prerequisites (once)

| Tool | Check | Notes |
|---|---|---|
| Docker Desktop | `docker info` | Must be **running** — local Supabase runs in containers |
| Node.js 20+ | `node --version` | Also provides `npx`, used to run the Supabase CLI |
| Python 3.11+ | `python --version` | |
| Git, GitHub CLI | `git --version`, `gh auth status` | |

The Supabase CLI does not need a separate install: every command below runs
it with `npx supabase@latest`.

## 1. Clone and install dependencies

```powershell
git clone https://github.com/SarthakMaheshwari1407/LegalCompass.git legalcompass
cd legalcompass

# web (Next.js)
cd web
npm ci
cd ..

# agent-service (FastAPI) in a virtual environment
cd agent-service
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt -r requirements-dev.txt
cd ..
```

`requirements-dev.txt` holds the test-only packages (pytest, pytest-asyncio,
psycopg). The service itself runs without them.

## 2. Start local Supabase

```powershell
npx supabase@latest start
```

The first run downloads the Docker images (several minutes). It then applies
every file in `supabase/migrations/` in order. When it finishes, print the
local URLs and keys:

```powershell
npx supabase@latest status -o env
```

You need `API_URL`, `PUBLISHABLE_KEY` and `SECRET_KEY` from that output.
Studio (a web UI for the database) is at http://127.0.0.1:54323.

## 2b. Start Redis

The AI rate limits use Redis (token buckets):

```powershell
docker compose up -d        # from the repo root: starts Redis on :6379
```

Without Redis, every AI route answers 503, deliberately: if requests can't
be counted, they aren't allowed to spend.

## 3. Create the env files

Both files are git-ignored. Generate one shared secret for the web ↔
agent-service connection:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

```powershell
Copy-Item agent-service\.env.example agent-service\.env
Copy-Item web\.env.example web\.env.local
```

Edit **`agent-service/.env`**:

| Variable | Value |
|---|---|
| `SUPABASE_URL` | `http://127.0.0.1:54321` |
| `SUPABASE_SERVICE_ROLE_KEY` | `SECRET_KEY` from `supabase status` |
| `GEMINI_API_KEY` | your own key from https://aistudio.google.com |
| `INTERNAL_API_KEY` | the secret you generated |

Edit **`web/.env.local`**:

| Variable | Value |
|---|---|
| `NEXT_PUBLIC_SUPABASE_URL` | `http://127.0.0.1:54321` |
| `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` | `PUBLISHABLE_KEY` from `supabase status` |
| `INTERNAL_API_KEY` | the **same** secret |

Leave the optional `ANTHROPIC_API_KEY` empty, not as a placeholder — any
non-empty value is treated as a real key. The Gemini key is also used for
embeddings (vector Similar Cases).

## 4. Seed demo data

```powershell
.\agent-service\.venv\Scripts\python supabase\seed.py
```

This creates (password for all: `ChangeMe123!seed`, override with
`SEED_PASSWORD`):

| Account | Role |
|---|---|
| `admin.outlawedindia@seed.outlawedotr.local` | admin |
| `reader@seed.outlawedotr.local` | individual (reader) |
| KSLSA, Haveri, Chikkaballapur, Kolar DLSA accounts | verified organisations |
| Ramanagara DLSA | organisation with a pending verification request |

…and 8 posts (5 approved, 3 pending) with demo discussions and peer
reviews. It then embeds the approved posts with Gemini (skipped if
`GEMINI_API_KEY` is not set). The script is safe to re-run.

After approving more posts, embed them with:

```powershell
.gent-service\.venv\Scripts\python agent-service\scriptsackfill_embeddings.py
```

If PowerShell prints a `UnicodeEncodeError`, run
`$env:PYTHONIOENCODING = "utf-8"` first.

## 5. Run the four processes

Use four terminals, each starting in the repo root.

```powershell
# Terminal 1 — agent-service on :8000
cd agent-service
.\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

```powershell
# Terminal 2 — public / organisation portal on :3000
cd web
npm run dev
```

```powershell
# Terminal 3 — admin portal on :3001
cd web
npm run dev:admin
```

```powershell
# Terminal 4 — ingestion worker (redacts and structures uploads)
cd agent-service
.\.venv\Scripts\python -m app.worker
```

Without the worker, uploads are accepted but stay "processing".

## 6. Check it works

```powershell
Invoke-RestMethod http://127.0.0.1:8000/health
```

Expect `status: ok` and `credentials.supabase_service_role`,
`credentials.gemini_api_key` and `credentials.internal_api_key` all `True`.

Then:

- http://localhost:3000 → sign in as `reader@seed.outlawedotr.local`; the
  feed shows the seeded posts.
- http://localhost:3001 → sign in as `admin.outlawedindia@seed.outlawedotr.local`;
  `/moderation` lists the 3 pending posts.

## 7. Or: run it all in Docker (one command)

After steps 2–4 (Supabase running, both env files, seed data), this builds
and starts everything else in containers:

```powershell
docker compose --profile app up -d --build
docker compose --profile app ps        # wait until every service says (healthy)
```

| Service | URL |
|---|---|
| Public portal | http://localhost:3000 |
| Admin portal | http://localhost:3001 |
| agent-service | http://localhost:8000/health |
| Grafana / Prometheus | http://localhost:3003 / http://localhost:9090 |

- **What runs:** the two portals, the agent-service API, the worker (its
  own container), Redis, Prometheus and Grafana. Each one has a health
  check.
- **Free by default:** AI is simulated (FakeLLM). To use Gemini, start it
  with `$env:AI_PROVIDER="gemini"` set. `$env:DEMO_MODE="true"` runs it
  exactly like the public demo (docs/DEPLOY.md).
- **Stop the host processes first.** The containers use the same ports as
  the host processes from step 5. Stop with
  `docker compose --profile app down`; plain `docker compose up -d` still
  starts only Redis.
- **Env files:** the containers read `agent-service/.env` and
  `web/.env.local`, and compose replaces only the addresses that differ
  inside Docker.
  - Supabase is reached at `host.docker.internal`.
  - The web server gets its own `SUPABASE_INTERNAL_URL`, while the browser
    keeps using `127.0.0.1:54321`. The session cookie is named after the
    browser's URL, so sign-in works across both.
- **Stop the Docker worker before running the Python tests.** It claims
  jobs from the same local database, and the worker tests then time out:
  `docker compose --profile app stop worker`.
- **Rebuild the web images after editing `web/.env.local`.** Its
  `NEXT_PUBLIC_*` values are compiled in at build time, from a build
  secret, so they are never stored in an image layer.

## Everyday commands

| Task | Command |
|---|---|
| Rebuild the database from migrations (wipes data) | `npx supabase@latest db reset`, then re-run the seed (step 4) |
| Stop Supabase (keeps data) | `npx supabase@latest stop` |
| Show URLs and keys | `npx supabase@latest status -o env` |
| Add a schema change | new file `supabase/migrations/<YYYYMMDDHHMMSS>_<name>.sql`, mirror it in `supabase/schema.sql`, then `db reset` |

`supabase/schema.sql` is the same end state as all migrations combined, for
reading the schema in one place. `supabase db reset` uses the migrations.

## Running the tests

Three checks run on every pull request (`.github/workflows/ci.yml`). Run the
same ones locally before pushing:

```powershell
# web: lint, type-check (runs `next typegen` first), unit tests (vitest)
cd web
npm run lint
npm run typecheck
npm test
cd ..

# agent-service: unit tests + RLS tests
cd agent-service
.\.venv\Scripts\python -m pytest -q
cd ..
```

Web unit tests live next to the code as `*.test.ts` (e.g.
`web/lib/submissions/registerUpload.test.ts`: a repeated or simultaneous
upload with the same `client_request_id` creates one submission).

What the Python tests cover:

| File | What it checks | Needs |
|---|---|---|
| `tests/test_fake_llm.py` | FakeLLM: canned answers, latency, injected errors | nothing |
| `tests/test_redaction.py` | `chunk_text` and how chunk risk levels decide cleared vs manual review | nothing |
| `tests/test_similarity_retrieval.py` | vector → lexical → recent fallback for Similar Cases | nothing |
| `tests/test_rls.py` | what anonymous, reader, unverified org, verified org and admin can select / insert / update | local Supabase running |
| `tests/test_worker.py` | job queue worker: 200 jobs × 8 workers, crash recovery, zombie worker, retries, shutdown | local Supabase running, no other queued jobs |
| `tests/test_pipeline.py` | each stage handler with FakeLLM, redaction checkpoints, review and approval triggers, upload → draft end to end | local Supabase running, no other queued jobs |

Useful variations:

```powershell
.\.venv\Scripts\python -m pytest -q -m "not db"      # skip the database tests
.\.venv\Scripts\python -m pytest -q tests/test_rls.py # only the RLS tests
.\.venv\Scripts\python -m pytest -q -k redaction      # tests whose name contains "redaction"
```

**Tests never call a real LLM.** `tests/conftest.py` sets `APP_ENV=test`
(so `.env` files are not loaded at all) and `AI_PROVIDER=fake`, so every AI call
goes to `app/clients/fake_llm.py`. Your Gemini key is never read during tests.

**The RLS tests don't leave data behind.** Each test creates its users and
posts inside one transaction and rolls it back. They connect to
`postgresql://postgres:postgres@127.0.0.1:54322/postgres` (override with
`RLS_DATABASE_URL`). If Supabase is not running they are *skipped*; in CI,
`REQUIRE_DB_TESTS=1` makes that a failure instead.

The worker tests commit real rows (workers use their own connections), so
each test creates its own org and deletes it afterwards. They refuse to run
if the database already has queued jobs from other data, because their fake
handlers would process them: run `npx supabase@latest db reset` first.

### Running the ingestion worker

```powershell
cd agent-service
.\.venv\Scripts\python -m app.worker     # Ctrl+C stops it gracefully
```

It needs two settings in `agent-service/.env`:

- `DATABASE_URL`: the local database,
  `postgresql://postgres:postgres@127.0.0.1:54322/postgres`;
- `EXTRACTED_TEXT_MASTER_KEY`: the worker encrypts extracted text with it.
  Generate one once:

  ```powershell
  .\.venv\Scripts\python -c "from app.services.envelope import generate_master_key; print(generate_master_key())"
  ```

The worker refuses to start without a valid master key. It claims jobs from
`ingestion_jobs` and runs their stages:

- **extract**: download the upload, extract its text;
- **redact**: LLM redaction, at most `REDACTION_CONCURRENCY` (default 3)
  chunks at a time, each chunk checkpointed so a retry only redoes the
  missing ones;
- **structure**: turn the cleared text into a *draft* post for the org to
  review;
- **embed_post**: runs when an admin approves a post;
- **retention_sweep**: hourly, removes raw files and extracted text
  `RETENTION_DAYS` (default 30) after clearance (see docs/PRIVACY.md).

The worker logs JSON lines and serves Prometheus metrics on
http://localhost:9100/metrics. For dashboards, run
`docker compose -f observability/docker-compose.yml up -d` and open Grafana
at http://localhost:3003 (see docs/OBSERVABILITY.md).

Check the audit log hasn't been tampered with:
`.\.venv\Scripts\python scripts\verify_audit_chain.py`

A risky or long document stops after redact (`waiting_review`) until an admin
clears it in `/ingestion-queue`. Embedding needs `GEMINI_API_KEY`; without it
embed jobs end as `dead` with a clear error. Tuning: `WORKER_CONCURRENCY`,
`WORKER_LEASE_SECONDS`, `WORKER_HEARTBEAT_SECONDS`, `REDACTION_CONCURRENCY`
(see `agent-service/.env.example`).

To try the pipeline without spending API credit, run the worker on FakeLLM
(see the next section).

### Running the app on FakeLLM

`AI_PROVIDER=fake` also works for the running service: demos and load tests
with no key and no cost. Set it in `agent-service/.env`, plus any of:

| Variable | Default | Meaning |
|---|---|---|
| `FAKE_LLM_LATENCY_MS` | `0` | delay added to every AI call |
| `FAKE_LLM_FAILURE_RATE` | `0` | share of calls that fail, 0.0–1.0 |
| `FAKE_LLM_ERRORS` | `429` | which errors to inject: any of `timeout,429,500,400` |
| `FAKE_LLM_SEED` | random | makes the injected failures repeatable |

Answers are placeholders ("Fake title", …), so this is for testing the
plumbing, not for judging output quality.

### Search benchmarks (synthetic data)

`EMBEDDING_PROVIDER=hashing` swaps Gemini embeddings for a free, local,
non-semantic embedder. Use it only for benchmarks. To generate 100,000
synthetic insights, compare indexes and load-test search, see
docs/SEARCH_BENCHMARKS.md. The load test copies them into `posts`; always
finish with `.\.venv\Scripts\python scriptsenchmarkench_posts.py unload`.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `failed to connect to the docker API` | Start Docker Desktop and wait until it says "running" |
| Port 54321/54322 already in use | Another Supabase project is running: `npx supabase@latest stop --all` |
| `/health` shows `internal_api_key: false`, or AI features show canned answers | `INTERNAL_API_KEY` is missing, a placeholder, or different between the two env files |
| Similar cases says `retrieval_mode: lexical` or `recent` | Posts have no embeddings yet (run the backfill above) or `GEMINI_API_KEY` is missing |
