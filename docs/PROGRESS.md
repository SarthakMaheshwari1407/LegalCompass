SPRINT MODE: ON

## Done
- Setup — sprint progress tracker — PR #1 — merged 2026-12-11
- Step 1 — Understand the codebase (docs/ONBOARDING.md) — PR #2 — merged 2026-12-11
- Step 2 — Run everything locally (docs/LOCAL_SETUP.md) — PR #3 — merged 2026-12-11
- Step 3 — Remove the mock data store — PR #4 — merged 2026-12-11
- Step 4 — Fix authorization bugs — PR #5 — merged 2026-12-11
- Step 4b — Make vector search actually work — PR #6 — merged 2026-12-11
- Step 5 — Test setup + FakeLLM + RLS tests + CI — PR #7 — merged 2026-12-11

## In progress
- (none)

## Known issues / decisions to revisit
- Lint and tsc pass as of Step 3 (the 27 imported lint errors are fixed).
- Remaining minor authz notes: `post_feedback_summary` view bypasses RLS
  (exposes counts for unpublished posts).
- `schema.sql` parity with the migrations is still checked by hand. CI builds
  the database from `supabase/migrations/` only, so a migration missing from
  `schema.sql` would not fail CI. Revisit when convenient.
- Embeddings: only approved posts are embedded (seed + backfill script).
  Embedding on approval is wired up in Step 8 (embed_post job).
- Tests: 60 pytest tests (FakeLLM, redaction, retrieval, 31 RLS). RLS tests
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
- Full list of security / mock-data problems: docs/ONBOARDING.md section 5.

## Next step
- Step 6 — Job queue: schema (branch feat/job-queue-schema)

Sprint order: 1, 2, 3, 4, 4b, 5, 6, 7, 8, 9, 10, 13, 14, 12, 11, 15, 16, 17, 18
