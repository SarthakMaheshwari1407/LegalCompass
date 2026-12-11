SPRINT MODE: ON

## Done
- Setup — sprint progress tracker — PR #1 — merged 2026-12-11
- Step 1 — Understand the codebase (docs/ONBOARDING.md) — PR #2 — merged 2026-12-11
- Step 2 — Run everything locally (docs/LOCAL_SETUP.md) — PR #3 — merged 2026-12-11
- Step 3 — Remove the mock data store — PR #4 — merged 2026-12-11

## In progress
- (none)

## Known issues / decisions to revisit
- Lint and tsc pass as of Step 3 (the 27 imported lint errors are fixed).
- For Step 4: AI routes (rag-query, applicability, discussion-summary,
  translate, similar-cases) still accept anonymous callers; similar-cases and
  search still ignore `visibility`/`is_anonymous` in agent-service SQL;
  admin "clear ingestion" doesn't record who/when; no rate limiting yet.
- Structuring (`/api/agent/structure`) now accepts only text files; PDFs/DOCX
  go through raw uploads (extraction + redaction first).
- Lexical search returned nothing for a plain-English query, so similar-cases
  fell back to `recent` (websearch_to_tsquery ANDs every word). Look at this in Step 4b.
- `web/next-env.d.ts` is now untracked (generated); CI must run Next's
  type generation before `tsc --noEmit` (Step 5).
- Full list of security / mock-data problems: docs/ONBOARDING.md section 5.

## Next step
- Step 4 — Fix authorization bugs (branch fix/authz)

Sprint order: 1, 2, 3, 4, 4b, 5, 6, 7, 8, 9, 10, 13, 14, 12, 11, 15, 16, 17, 18
