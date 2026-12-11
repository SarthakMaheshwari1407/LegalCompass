"""Verify the hash chain of the audit_events table.

The database computes each row's hash when the row is written (trigger
append_audit_chain in supabase/schema.sql). This recomputes every hash
independently, in Python, and checks that each row points at the one before
it. A changed field, a deleted row or a reordered row all break the chain.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

GENESIS = "0" * 64

# Fetches rows in chain order, rendering the timestamp exactly like
# audit_canonical() does. details::text is jsonb's own normalised text form.
CHAIN_QUERY = """
select id,
       to_char(at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"') as at,
       actor_id::text as actor_id, action, target_type, target_id,
       details::text as details, prev_hash, hash
from audit_events
order by id
"""


def _field(value: object) -> str:
    """Length-prefixed, like audit_field() in SQL: '5:hello', '-' for null."""
    if value is None:
        return "-"
    text = str(value)
    return f"{len(text)}:{text}"


def canonical(row: dict) -> str:
    return "".join(
        _field(row[name])
        for name in ("id", "at", "actor_id", "action", "target_type", "target_id", "details", "prev_hash")
    )


def row_hash(row: dict) -> str:
    return hashlib.sha256(canonical(row).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class ChainProblem:
    id: int
    reason: str


def verify_chain(rows: list[dict]) -> list[ChainProblem]:
    """Every problem found, in chain order. An empty list means intact."""
    problems: list[ChainProblem] = []
    previous = GENESIS
    for row in rows:
        if row["prev_hash"] != previous:
            problems.append(ChainProblem(row["id"], "does not follow the previous row (a row before it was changed or deleted)"))
        if row_hash(row) != row["hash"]:
            problems.append(ChainProblem(row["id"], "its contents no longer match its hash (the row was changed)"))
        previous = row["hash"]
    return problems
