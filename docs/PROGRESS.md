SPRINT MODE: ON

## Done
- Setup — sprint progress tracker — PR #1 — merged 2026-12-11
- Step 1 — Understand the codebase (docs/ONBOARDING.md) — PR #2 — merged 2026-12-11
- Step 2 — Run everything locally (docs/LOCAL_SETUP.md) — PR #3 — merged 2026-12-11

## In progress
- (none)

## Known issues / decisions to revisit
- `npm run lint` fails on the imported code (27 errors, pre-existing; mostly
  react-hooks/error-boundaries in pages Step 3 rewrites). Step 3 must leave
  lint passing; until then, docs-only PRs are merged with tsc passing.
- Lexical search returned nothing for a plain-English query, so similar-cases
  fell back to `recent` (websearch_to_tsquery ANDs every word). Look at this in Step 4b.
- `web/next-env.d.ts` is now untracked (generated); CI must run Next's
  type generation before `tsc --noEmit` (Step 5).
- Full list of security / mock-data problems: docs/ONBOARDING.md section 5.

## Next step
- Step 3 — Remove the mock data store (branch fix/remove-mock-store)

Sprint order: 1, 2, 3, 4, 4b, 5, 6, 7, 8, 9, 10, 13, 14, 12, 11, 15, 16, 17, 18
