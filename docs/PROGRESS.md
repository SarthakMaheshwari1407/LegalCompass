SPRINT MODE: ON

## Done
- Setup — sprint progress tracker — PR #1 — merged 2026-12-11
- Step 1 — Understand the codebase (docs/ONBOARDING.md) — PR #2 — merged 2026-12-11
- Step 2 — Run everything locally (docs/LOCAL_SETUP.md) — PR #3 — merged 2026-12-11
- Step 3 — Remove the mock data store — PR #4 — merged 2026-12-11
- Step 4 — Fix authorization bugs — PR #5 — merged 2026-12-11
- Step 4b — Make vector search actually work — PR #6 — merged 2026-12-11

## In progress
- (none)

## Known issues / decisions to revisit
- Lint and tsc pass as of Step 3 (the 27 imported lint errors are fixed).
- Remaining minor authz notes: `post_feedback_summary` view bypasses RLS
  (exposes counts for unpublished posts); `schema.sql` parity with the
  migrations is checked by hand — add a CI check in Step 5.
- Embeddings: only approved posts are embedded (seed + backfill script).
  Embedding on approval is wired up in Step 8 (embed_post job).
- pytest is set up in agent-service (requirements-dev.txt, pytest.ini) with
  3 retrieval tests; Step 5 adds FakeLLM, RLS tests and CI.
- Structuring (`/api/agent/structure`) now accepts only text files; PDFs/DOCX
  go through raw uploads (extraction + redaction first).
- `web/next-env.d.ts` is now untracked (generated); CI must run Next's
  type generation before `tsc --noEmit` (Step 5).
- Full list of security / mock-data problems: docs/ONBOARDING.md section 5.

## Next step
- Step 5 — Test setup + FakeLLM + RLS tests (branch test/setup)

Sprint order: 1, 2, 3, 4, 4b, 5, 6, 7, 8, 9, 10, 13, 14, 12, 11, 15, 16, 17, 18
