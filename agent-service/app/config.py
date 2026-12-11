from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
# Tests set APP_ENV=test before importing the app (tests/conftest.py) so a
# developer's real keys in .env can never reach a test run.
if os.getenv("APP_ENV") != "test":
    load_dotenv(PROJECT_ROOT / ".env")
    load_dotenv(PROJECT_ROOT / "agent-service" / ".env", override=True)


def _int_env(name: str, default: int) -> int:
    raw = os.getenv(name)
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


# Demo mode, for a public demo anyone can sign in to. Generation always uses
# FakeLLM and embeddings the local hashing embedder, whatever AI_PROVIDER and
# EMBEDDING_PROVIDER say, so strangers can never spend the Gemini budget.
# DEMO_ALLOW_REAL_AI=true lifts the lock (a private, invite-only demo).
DEMO_MODE = os.getenv("DEMO_MODE", "false").strip().lower() == "true"
DEMO_AI_LOCKED = DEMO_MODE and os.getenv("DEMO_ALLOW_REAL_AI", "false").strip().lower() != "true"


def _provider_env(name: str, default: str, demo_value: str) -> str:
    if DEMO_AI_LOCKED:
        return demo_value
    return os.getenv(name, default).strip().lower()

@dataclass(frozen=True)
class Settings:
    app_name: str = "OUTLAWED OTR Agent Service"
    environment: str = os.getenv("APP_ENV", "development")

    supabase_url: str | None = os.getenv("SUPABASE_URL")
    supabase_service_role_key: str | None = os.getenv("SUPABASE_SERVICE_ROLE_KEY")
    demo_mode: bool = DEMO_MODE
    ai_provider: str = _provider_env("AI_PROVIDER", "gemini", demo_value="fake")
    gemini_api_key: str | None = os.getenv("GEMINI_API_KEY")
    anthropic_api_key: str | None = os.getenv("ANTHROPIC_API_KEY")
    internal_api_key: str | None = os.getenv("INTERNAL_API_KEY")

    # Every generative feature uses one selected provider/model so prompts stay
    # consistent across structuring, redaction, translation, and grounded chat.
    gemini_model: str = os.getenv("GEMINI_MODEL", "gemini-3.6-flash")
    gemini_fallback_model: str = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.7-flash")
    claude_model: str = os.getenv("CLAUDE_MODEL", "claude-opus-5")

    # THE single definition of the embedding model and size. The live service,
    # scripts/backfill_embeddings.py and supabase/seed.py all read these, so
    # stored post vectors and query vectors always come from the same model.
    # (Mixing models gives silently wrong similarity scores, not errors.)
    # Gemini's embedding models can shorten their output, and 1536 matches the
    # posts.embedding vector(1536) column — changing it needs a migration.
    embedding_model: str = os.getenv("EMBEDDING_MODEL", "gemini-embedding-001")
    # "gemini", or "hashing": a free, local, deterministic embedding for
    # benchmarks and load tests at scale (services/hashing_embedder.py). Not
    # semantic: never use it for real search quality.
    embedding_provider: str = _provider_env("EMBEDDING_PROVIDER", "gemini", demo_value="hashing")
    embedding_dimensions: int = 1536

    storage_bucket: str = os.getenv("RAW_SUBMISSIONS_BUCKET", "raw-submissions")

    # Redaction chunking. Roughly 4 characters per token, so ~12k characters is
    # the ~3k-token window the architecture spec calls for. A document needing
    # more than max_auto_chunks passes to needs_manual_review instead of
    # cleared: more chunks means more chances the model missed an identifier.
    redaction_chunk_chars: int = _int_env("REDACTION_CHUNK_CHARS", 12_000)
    redaction_max_auto_chunks: int = _int_env("REDACTION_MAX_AUTO_CHUNKS", 3)
    # At most this many chunks of ONE document are sent to the LLM at once, so
    # a 40-chunk transcript can't fire 40 simultaneous calls and trip the
    # provider's rate limit for everyone.
    redaction_concurrency: int = _int_env("REDACTION_CONCURRENCY", 3)
    max_upload_chars: int = _int_env("MAX_UPLOAD_CHARS", 400_000)

    request_timeout_seconds: float = float(os.getenv("AGENT_TIMEOUT_SECONDS", "120"))

    # Ingestion worker (python -m app.worker). It connects to Postgres directly;
    # locally that is the Supabase database: postgresql://postgres:postgres@127.0.0.1:54322/postgres
    database_url: str | None = os.getenv("DATABASE_URL")
    worker_concurrency: int = _int_env("WORKER_CONCURRENCY", 4)
    # A job's lease is renewed every heartbeat; three missed beats and another
    # worker may take the job over.
    worker_lease_seconds: float = float(os.getenv("WORKER_LEASE_SECONDS", "180"))
    worker_heartbeat_seconds: float = float(os.getenv("WORKER_HEARTBEAT_SECONDS", "60"))
    worker_poll_seconds: float = float(os.getenv("WORKER_POLL_SECONDS", "1"))
    worker_shutdown_grace_seconds: float = float(os.getenv("WORKER_SHUTDOWN_GRACE_SECONDS", "30"))
    # Prometheus /metrics on this port (0 turns it off) and log format.
    worker_metrics_port: int = _int_env("WORKER_METRICS_PORT", 9100)
    log_format: str = os.getenv("LOG_FORMAT", "json").strip().lower()

    # ---- AI cost control (Step 16) -------------------------------------
    # Redis token buckets for AI requests: capacity = the per-minute figure
    # (the burst allowed), refilled continuously at that rate.
    redis_url: str = os.getenv("REDIS_URL", "redis://localhost:6379/0")
    ai_rate_per_user_per_min: int = _int_env("AI_RATE_PER_USER_PER_MIN", 20)
    ai_rate_per_org_per_min: int = _int_env("AI_RATE_PER_ORG_PER_MIN", 60)
    # Estimated cost, USD per million tokens. These are ASSUMED defaults: set
    # them to your provider's current prices for the model you use.
    llm_price_input_per_mtok: float = float(os.getenv("LLM_PRICE_INPUT_PER_MTOK", "0.30"))
    llm_price_output_per_mtok: float = float(os.getenv("LLM_PRICE_OUTPUT_PER_MTOK", "2.50"))
    # Circuit breaker per model.
    llm_breaker_failures: int = _int_env("LLM_BREAKER_FAILURES", 5)
    llm_breaker_cooldown_seconds: float = float(os.getenv("LLM_BREAKER_COOLDOWN_SECONDS", "30"))
    # Semantic cache for library answers: minimum cosine similarity for a hit.
    library_cache_similarity: float = float(os.getenv("LIBRARY_CACHE_SIMILARITY", "0.95"))

    # Envelope encryption of raw_submissions.extracted_text (app/services/envelope.py).
    # Only the worker needs these. Generate a key with:
    #   python -c "from app.services.envelope import generate_master_key; print(generate_master_key())"
    extracted_text_master_key: str | None = os.getenv("EXTRACTED_TEXT_MASTER_KEY")
    extracted_text_key_id: str = os.getenv("EXTRACTED_TEXT_KEY_ID", "local-1")

    # Retention: raw files and extracted text are removed this many days after
    # a submission's redaction is cleared. The sweep runs on the job queue.
    retention_days: int = _int_env("RETENTION_DAYS", 30)
    retention_sweep_seconds: int = _int_env("RETENTION_SWEEP_INTERVAL_SECONDS", 3600)

    @property
    def embeddings_enabled(self) -> bool:
        # Gemini embeddings use the same key as generation; hashing needs none.
        return self.embedding_provider == "hashing" or bool(self.gemini_api_key)

    @property
    def active_ai_model(self) -> str:
        if self.ai_provider == "fake":
            return "fake"
        return self.gemini_model if self.ai_provider == "gemini" else self.claude_model

    @property
    def ai_enabled(self) -> bool:
        if self.ai_provider == "fake":
            return True
        if self.ai_provider == "gemini":
            return bool(self.gemini_api_key)
        if self.ai_provider == "anthropic":
            return bool(self.anthropic_api_key)
        return False


settings = Settings()
