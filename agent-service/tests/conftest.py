"""Shared test setup. Runs before any test module imports the app.

Hard rule: tests never call a real LLM. Setting APP_ENV=test stops
app/config.py from loading .env files, and AI_PROVIDER=fake routes every
ai_client call to FakeLLM — so even a machine with a real GEMINI_API_KEY in
agent-service/.env cannot spend credit from a test run.
"""

from __future__ import annotations

import asyncio
import os

os.environ["APP_ENV"] = "test"
os.environ["AI_PROVIDER"] = "fake"
# A fixed, test-only master key ("test-only-master-key-32-bytes!!!"): never a real one.
os.environ["EXTRACTED_TEXT_MASTER_KEY"] = "dGVzdC1vbmx5LW1hc3Rlci1rZXktMzItYnl0ZXMhISE"
os.environ["EXTRACTED_TEXT_KEY_ID"] = "test-1"
for _key in ("GEMINI_API_KEY", "ANTHROPIC_API_KEY", "SUPABASE_SERVICE_ROLE_KEY"):
    os.environ.pop(_key, None)

import pytest  # noqa: E402

from app.clients import fake_llm as fake_llm_module  # noqa: E402
from app.config import settings  # noqa: E402

assert settings.ai_provider == "fake", "tests must run against FakeLLM"
assert not settings.gemini_api_key, "tests must not see a real Gemini key"


@pytest.fixture(autouse=True)
def fake_llm() -> fake_llm_module.FakeLLM:
    """A fresh FakeLLM per test (no latency, failures or history), and closed
    circuit breakers, so failures injected by one test can't leak into the next."""
    from app.clients.ai_client import reset_breakers

    reset_breakers()
    return fake_llm_module.reset_fake_llm()


def pytest_asyncio_loop_factories(config, item):
    """Run async tests on a selector event loop.

    psycopg's async mode can't use the Proactor loop that Windows uses by
    default; the selector loop works on every platform, so CI and Windows
    laptops run the tests the same way.
    """
    return {"selector": asyncio.SelectorEventLoop}


@pytest.fixture
def seed():
    """A committed test org that can own submissions; deleted afterwards."""
    from tests.db import connect_or_skip
    from tests.worker_support import Seed

    conn = connect_or_skip(autocommit=True)
    with conn:
        # Workers claim ANY due job, so jobs left over from other data would be
        # picked up by the tests' fake handlers.
        leftover = conn.execute(
            """select count(*) from ingestion_jobs
               where status in ('queued', 'running') and stage <> 'retention_sweep'"""
        ).fetchone()[0]
        if leftover:
            pytest.fail(
                f"{leftover} queued/running jobs already exist in the local database; "
                "the worker tests would process them. Run `supabase db reset` first."
            )
        s = Seed(conn)
        try:
            yield s
        finally:
            s.cleanup()


@pytest.fixture
async def pool():
    """The worker's own connection pool, against the local database."""
    from app.worker.db import create_pool
    from tests.db import DATABASE_URL, connect_or_skip

    connect_or_skip().close()
    async with create_pool(DATABASE_URL, max_size=24) as p:
        yield p
