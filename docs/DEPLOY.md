# Deploying LegalCompass

This guide puts a public demo on one small virtual server (VPS), backed by
**your own new Supabase project**. Never use the hackathon project. The
public demo runs on simulated AI by default, so strangers can't spend your
Gemini budget. Section 6 switches a private deployment to the real model.

## 1. What runs where

| Piece | Where | Why |
|---|---|---|
| Postgres, Auth, Storage | Supabase (your project, free plan to start) | Managed database with RLS, auth and file storage; nothing to operate |
| Public portal, admin portal | VPS, Docker (`web`, `web-admin`) | Two builds of the same Next.js app |
| agent-service API | VPS, Docker (`agent-api`) | Not public: only the web apps call it, over the private Docker network |
| Ingestion worker | VPS, Docker (`worker`) | **Its own long-running process**: it polls the Postgres job queue and holds leases, so it can't be a request-scoped function |
| Redis | VPS, Docker | Rate-limit token buckets; losing it only resets the counters |
| Caddy | VPS, Docker | HTTPS (automatic Let's Encrypt certificates) and routing to the two portals |
| Prometheus, Grafana | VPS, Docker | Worker metrics; Grafana only through an SSH tunnel |

Everything on the VPS is defined in
[deploy/docker-compose.prod.yml](../deploy/docker-compose.prod.yml). It uses
the same images as the local `docker compose --profile app` stack.

## 2. Why one VPS (and not Vercel, Render or Fly.io)

The deciding requirement is the worker. It must run all the time, next to an
API, two Next.js servers and Redis.

- **A single VPS with Docker Compose (chosen).** One fixed monthly price for
  everything, and the worker is just another container. It is the same
  compose setup as local development, so there's nothing new to learn or
  debug. Small 2 vCPU / 4 GB servers (for example Hetzner Cloud's smallest
  shared-CPU plans) cost a few euros a month; check current prices. The
  cost of this choice: you patch the OS, and there is one server, so no
  automatic failover.
- **Vercel + a separate worker host.** Vercel suits the Next.js apps, but
  its functions are request-scoped, so the worker, the API and Redis would
  still need a second provider. That means two bills, and the web apps
  would call agent-service over the public internet.
- **Render / Railway.** Background workers and Redis are built in and there
  is no server to patch. But every service is billed separately: six
  always-on services cost several times one small VPS.
- **Fly.io.** Process groups run the API and worker from one image, which is
  a good fit. Per-machine pricing and a separate managed Redis put it
  between the two options above. A reasonable next step if one server stops
  being enough.

For a demo with little traffic, one VPS is the cheapest setup that still
runs the real architecture. The benchmarks in
[SEARCH_BENCHMARKS.md](SEARCH_BENCHMARKS.md) show that the database is the
first bottleneck, not the app servers, so more app servers wouldn't help
first anyway.

## 3. Create your Supabase project

1. At [supabase.com](https://supabase.com), create a **new** project (your
   own account, not the hackathon one). Save the database password.
2. From your machine, in the repo root, push the schema:

   ```powershell
   npx supabase@3.6.0 login
   npx supabase@3.6.0 link --project-ref <your-project-ref>
   npx supabase@3.6.0 db push
   ```

   This applies every migration in `supabase/migrations/`: tables, RLS
   policies, functions and the storage bucket. Run `supabase unlink`
   afterwards, so that no later local command can reach this project by
   accident.
3. In **Authentication → URL configuration**, set the Site URL to
   `https://<PUBLIC_DOMAIN>` and add `https://<ADMIN_DOMAIN>/**` to the
   redirect URLs.
4. From **Project Settings**, note the project URL, the publishable key, the
   secret (service role) key and a database connection string. The worker
   needs real transactions, so use the **direct** connection, or the
   **session** pooler (port 5432) if your server has no IPv6. Don't use the
   transaction pooler.

## 4. Set up the server

On a fresh Ubuntu 24.04 VPS:

```bash
# Docker Engine + compose plugin
curl -fsSL https://get.docker.com | sh
# Next.js builds want more than 4 GB at peak: add swap
sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile
# Only SSH and HTTP(S) in
sudo ufw allow OpenSSH && sudo ufw allow 80 && sudo ufw allow 443 && sudo ufw enable

git clone https://github.com/SarthakMaheshwari1407/LegalCompass.git legalcompass
cd legalcompass
cp deploy/agent.env.example deploy/agent.env
cp deploy/web.env.example deploy/web.env
```

Fill in both env files (they're git-ignored). Generate fresh secrets for
this deployment; never reuse local ones:
- `INTERNAL_API_KEY`: the same random value in both files.
- `EXTRACTED_TEXT_MASTER_KEY`: a new key. Losing it makes stored extracted
  text unreadable, so back it up somewhere safe.

Point two DNS records (A, and AAAA if you have IPv6) at the server, for
example `demo.example.org` and `admin.demo.example.org`.

## 5. Start it

```bash
export PUBLIC_DOMAIN=demo.example.org ADMIN_DOMAIN=admin.demo.example.org
export GRAFANA_ADMIN_PASSWORD='<a long random password>'
docker compose -f deploy/docker-compose.prod.yml up -d --build
docker compose -f deploy/docker-compose.prod.yml ps    # every service "healthy"
```

Seed the demo accounts and content. The seed runs inside the agent image,
so it reads only `deploy/agent.env` and never a local `.env`. Choose your
own demo password; it is shown on the public login pages.

```bash
docker run --rm --env-file deploy/agent.env -e DEMO_MODE=true -e PYTHONPATH=/app \
  -e SEED_PASSWORD='<demo password>' -v "$PWD/supabase:/seed:ro" \
  legalcompass-agent python /seed/seed.py
```

Put the same password in `deploy/web.env` as `NEXT_PUBLIC_DEMO_PASSWORD`,
then rebuild the web apps (`up -d --build web web-admin`).

The seed creates a reader, verified organisations (for example
`kslsa@seed.outlawedotr.local`) and the admin
`admin.outlawedindia@seed.outlawedotr.local`. In demo mode the login pages
offer each one as a one-click sign-in. With `DEMO_MODE=true` the seed
embeds posts with the same local embedder the demo queries with, so
similar-case search stays consistent.

Check it: open `https://<PUBLIC_DOMAIN>`, use the one-click reader sign-in,
and try Search and Similar cases. In demo mode nothing is generated, so:
- Similar cases lists matches with the note "Demo mode: no AI model was
  called".
- Ask the library replies that it found no reliable answer, because a
  placeholder cites no sources and the citation check rejects it.
- Text features (translation and so on) return a placeholder marked
  "Demo mode". For metrics, open an SSH tunnel
(`ssh -L 3003:localhost:3003 <server>`) and go to http://localhost:3003.

## 6. Demo mode vs the real model

| | Public demo (`DEMO_MODE=true`, the default) | Private deployment (`DEMO_MODE=false`) |
|---|---|---|
| Generation | FakeLLM, **always**: `AI_PROVIDER` is ignored | `AI_PROVIDER=gemini` + `GEMINI_API_KEY` |
| Embeddings | Local hashing embedder (free, not semantic) | Gemini embeddings |
| Login pages | One-click cards for the seeded accounts | No demo accounts or password in the build |
| Similar cases | Retrieval order, marked "Demo mode: no AI model was called" | Re-ranked and explained by the model |
| Ask the library | "No reliable answer" (nothing generated, so nothing to cite) | Cited, verified answers |

The lock is in `agent-service/app/config.py`. With `DEMO_MODE=true`, the
service uses FakeLLM even if a key and `AI_PROVIDER=gemini` are set. A
mistaken env file therefore can't start spending money. For a demo that
should use the real model (for example, behind the admin basic-auth), set
`DEMO_ALLOW_REAL_AI=true` as well.

To switch a deployment to the real model:
1. In `deploy/agent.env` set `AI_PROVIDER=gemini` and `GEMINI_API_KEY=…`.
   Set real prices in `LLM_PRICE_INPUT_PER_MTOK` / `LLM_PRICE_OUTPUT_PER_MTOK`
   so budgets are accurate. Set each organisation's monthly budget in the
   admin dashboard (default $5).
2. Re-embed the library with Gemini, because demo-mode vectors come from a
   different model and would give wrong similarity scores. Clear the vectors
   in the Supabase SQL editor (`update posts set embedding = null;`), then:

   ```bash
   docker run --rm --env-file deploy/agent.env -e PYTHONPATH=/app \
     legalcompass-agent python -c "import asyncio; from app.services.embeddings import backfill_missing_embeddings as b; asyncio.run(b())"
   ```
3. Rebuild and restart with the lock off:
   `DEMO_MODE=false docker compose -f deploy/docker-compose.prod.yml up -d --build`.
   The login pages then lose the demo cards. Change or remove the seeded
   accounts' passwords, because the demo password was public.

## 7. Operating it

- **Update:** `git pull && docker compose -f deploy/docker-compose.prod.yml up -d --build`.
  The worker gets 40 s to finish in-flight jobs. Any job it doesn't finish
  is re-claimed when its lease expires, so nothing is lost.
- **Logs:** `docker compose -f deploy/docker-compose.prod.yml logs -f worker`
  (JSON lines, one per event, with the job id).
- **New migrations:** `npx supabase@3.6.0 db push` against your project, then
  unlink. Run it before deploying code that needs the migration.
- **Backups:** Supabase backs up the database daily on paid plans. On the
  free plan, take your own `pg_dump`. The VPS holds no state except Caddy's
  certificates.
- **Public demo hygiene:** anyone can use the one-click accounts, including
  the admin. Either protect the admin domain with Caddy's `basic_auth` (see
  [deploy/Caddyfile](../deploy/Caddyfile)), or accept that demo content
  changes and re-create the project from migrations plus the seed when it
  needs a reset.

## Not verified yet

The local all-in-Docker stack was run and checked end to end. This guide's
hosted steps (the VPS, DNS, Caddy certificates, a real Supabase project)
have **not been run yet**; the production compose file was only validated
with `docker compose config`. Expect small fixes on the first real
deployment.
