"""Shared settings for tests that need the LOCAL Supabase Postgres."""

from __future__ import annotations

import os

import psycopg
import pytest

DATABASE_URL = os.getenv(
    "RLS_DATABASE_URL", "postgresql://postgres:postgres@127.0.0.1:54322/postgres"
)


def connect_or_skip(**kwargs) -> psycopg.Connection:
    """Connect, or skip the test when Supabase isn't running.

    In CI (REQUIRE_DB_TESTS=1) a missing database is a failure instead.
    """
    try:
        return psycopg.connect(DATABASE_URL, connect_timeout=3, **kwargs)
    except psycopg.OperationalError as exc:
        if os.getenv("REQUIRE_DB_TESTS") == "1":
            raise
        pytest.skip(f"local Supabase database not reachable ({exc}); run `supabase start`")
