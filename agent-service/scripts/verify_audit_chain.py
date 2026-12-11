"""Check that nobody has changed the audit log.

    cd agent-service
    .venv/Scripts/python scripts/verify_audit_chain.py

Recomputes every audit_events hash and checks each row links to the one
before it. Exit code 0 = intact, 1 = tampering found (each broken row is
listed), 2 = could not check. Needs DATABASE_URL in agent-service/.env.

The last line printed is the newest hash. Keeping a copy of it somewhere
outside the database (a ticket, a log service) lets a later run prove that
the whole chain wasn't rewritten from scratch.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import psycopg  # noqa: E402
from psycopg.rows import dict_row  # noqa: E402

from app.config import settings  # noqa: E402
from app.services.audit import CHAIN_QUERY, verify_chain  # noqa: E402


def main() -> int:
    if not settings.database_url:
        print("DATABASE_URL is not set (agent-service/.env).")
        return 2
    with psycopg.connect(settings.database_url, row_factory=dict_row) as conn:
        rows = conn.execute(CHAIN_QUERY).fetchall()

    problems = verify_chain(rows)
    if problems:
        print(f"TAMPERING DETECTED: {len(problems)} problem(s) in {len(rows)} audit events")
        for problem in problems:
            print(f"  event {problem.id}: {problem.reason}")
        return 1
    print(f"Audit chain intact: {len(rows)} events.")
    if rows:
        print(f"Latest hash (keep a copy outside the database): {rows[-1]['hash']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
