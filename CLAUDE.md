# CLAUDE.md — LegalCompass (Outlawed OTR)

Read this file fully before every task. These rules apply to every session.

## What this project is

LegalCompass is a privacy-first knowledge platform for legal-aid organisations,
first built at JPMorgan Code for Good 2026 (Team 43) for Outlawed's
"On the Record" programme. Organisations upload session notes; the system
redacts personal data, structures the material into reusable insights, and
admins verify everything before it is published.

- `web/` — Next.js 16 app (public/org portal on :3000, admin portal on :3001)
  and API routes. Read `web/AGENTS.md` before changing Next.js code: this
  Next.js version has breaking changes.
- `agent-service/` — Python FastAPI service. The only place holding the
  Gemini key and the Supabase service-role key.
- `supabase/` — `schema.sql` (fresh databases) and `migrations/`.

## Who you are working with

The owner (Sarthak) is a student extending this project on his own, after the
hackathon. He is the only developer: there is no team to ask and no one else
reviewing PRs, so your PR descriptions are his main way of understanding each
change. He is still learning this codebase and must be able to explain every
line in a job interview. So:

- Prefer simple, readable code over clever code.
- Explain every change in plain English in the PR description.
- After every task, append an entry to `docs/LEARNING_LOG.md` (see format below).
- Do not add a dependency without saying in the PR why it is needed and what
  the alternative was.

## Hard rules — never break these

1. **Never commit secrets.** `.env`, `.env.*` (except `.env.example`), keys,
   `*.pem`, `*.ppk`, and `Team-43_Server_Details.txt` must never be staged.
   Run `git status` and check before every commit.
2. **Never commit `Outlawed_Datasets/`.** It is partner data from the hackathon.
3. **Never connect to the remote/shared Supabase project.** Use only the local
   stack started with `supabase start`.
4. **Never call the real LLM in tests.** Tests use the `FakeLLM` client.
   Real Gemini calls are only allowed in scripts under `scripts/eval/` and
   only when the task says so.
5. **Never put mock or in-memory data back into API routes.** The database is
   the single source of truth.
6. **Never weaken Row Level Security** or bypass it in client-facing code.

## Git workflow — follow on every task

1. Start from an up-to-date `main`: `git checkout main && git pull`.
2. Create a branch named for the task: `feat/...`, `fix/...`, `test/...`,
   `chore/...` or `docs/...`.
3. Commit in small, logical steps (one concern per commit). Use Conventional
   Commits: `feat(worker): add lease-based job claim`, `fix(comments): require auth on delete`.
4. Before the final commit, run the checks:
   - `cd web && npm run lint && npx tsc --noEmit`
   - `cd agent-service && python -m pytest -q` (once tests exist)
   If a check fails, fix it before committing.
5. Push the branch: `git push -u origin <branch>`.
6. Open a pull request with `gh pr create` containing:
   - **What changed** (bullets)
   - **Why** (the problem it solves)
   - **How to test it** (exact commands)
   - **Interview notes** (the 2–3 concepts this change demonstrates)
7. Commit messages and PR descriptions must NOT contain any
   `Co-Authored-By` line or "Generated with Claude Code" text. Sarthak is the
   only author.
8. Merging:
   - **Normal mode:** do NOT merge the PR. Sarthak reads it and merges it himself.
   - **Sprint mode** (only when `docs/PROGRESS.md` says `SPRINT MODE: ON`):
     if every check and test passes, merge it yourself with
     `gh pr merge --squash --delete-branch`, then `git checkout main && git pull`.
     Never merge a step whose checks fail.
9. Update `docs/PROGRESS.md` after every merged step (see below).
10. End each step by printing: the branch name, the PR link, and a 5-line
    summary of the change.

## docs/PROGRESS.md — the sprint's memory

Keep this file current so a brand-new session can continue where the last one
stopped. Format:

```
SPRINT MODE: ON            (or OFF)
## Done
- Step N — <name> — PR #<num> — merged <date>
## In progress
- Step N — what is finished, what is left, current branch
## Known issues / decisions to revisit
- ...
## Next step
- Step N
```

## LEARNING_LOG.md entry format

```
## <date> — <task name>
**What changed:** ...
**Concepts used:** (e.g. SKIP LOCKED, fencing token, idempotency key)
**Why this design:** ...
**Alternatives considered:** ...
**Likely interview questions:** 3 questions with short answers
```

## Coding conventions

- Python: type hints, small functions, `async` where the code is I/O-bound,
  pytest for tests.
- TypeScript: strict types, zod for input validation in every API route,
  consistent error JSON: `{ "error": "message" }`.
- SQL: every schema change is a new file in `supabase/migrations/` with a
  timestamp prefix, and is also reflected in `schema.sql`.
- Errors: never swallow an error silently. Log it and return a clear status.
