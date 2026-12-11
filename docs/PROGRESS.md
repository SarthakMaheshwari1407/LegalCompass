SPRINT MODE: ON

## Done
- Setup — sprint progress tracker — PR #1 — merged 2026-12-11
- Step 1 — Understand the codebase (docs/ONBOARDING.md) — PR #2 — merged 2026-12-11

## In progress
- (none)

## Known issues / decisions to revisit
- `npm run lint` fails on the imported code (27 errors, pre-existing; mostly
  react-hooks/error-boundaries in pages Step 3 rewrites). Step 3 must leave
  lint passing; until then, docs-only PRs are merged with tsc passing.
- Full list of security / mock-data problems: docs/ONBOARDING.md section 5.

## Next step
- Step 2 — Run everything locally (branch chore/local-dev)

Sprint order: 1, 2, 3, 4, 4b, 5, 6, 7, 8, 9, 10, 13, 14, 12, 11, 15, 16, 17, 18
