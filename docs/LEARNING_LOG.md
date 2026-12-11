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
