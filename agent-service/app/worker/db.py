"""Direct Postgres connections for the worker.

The rest of agent-service uses the Supabase REST client, which sends one
statement per HTTP request. The worker needs real transactions ("save the
result AND finish the job AND enqueue the next stage, or none of it"), so it
connects to Postgres itself.
"""

from __future__ import annotations

import json

from psycopg import AsyncConnection
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

# The privilege-guard triggers only let "privileged actors" move redaction
# columns, and they recognise the service role by its JWT claims. Every worker
# connection therefore announces itself as the service role, exactly like
# agent-service's REST calls do with the service-role key.
SERVICE_ROLE_CLAIMS = json.dumps({"role": "service_role"})


async def _configure(conn: AsyncConnection) -> None:
    await conn.execute(
        "select set_config('request.jwt.claims', %s, false)", [SERVICE_ROLE_CLAIMS]
    )


def create_pool(database_url: str, max_size: int) -> AsyncConnectionPool:
    """A pool opened with `async with create_pool(...) as pool:`.

    autocommit=True: single statements (claim, heartbeat) commit on their
    own; multi-statement work opens an explicit `conn.transaction()`.
    """
    return AsyncConnectionPool(
        database_url,
        min_size=1,
        max_size=max_size,
        open=False,
        configure=_configure,
        kwargs={"autocommit": True, "row_factory": dict_row},
    )
