"""Token accounting: who used how many tokens, for what, at what cost.

Every model call is attributed through a context variable set where the
work starts:
  * the API sets it in the AI guard (user, the user's org, route);
  * the worker sets it in each pipeline stage (the submission's org, stage).

The AI client then records each call with no extra parameters. Where the
rows are written is also part of the context (`sink`): the API writes
through Supabase REST, the worker through its Postgres pool, and tests
collect rows in a list. With no context set, calls are still counted in the
metrics, just not attributed.

Cost is an ESTIMATE from configured per-token prices
(LLM_PRICE_INPUT_PER_MTOK / LLM_PRICE_OUTPUT_PER_MTOK, USD per million
tokens). Set them to your provider's current prices.
"""

from __future__ import annotations

import contextvars
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from app.config import settings
from app.observability import LLM_COST, LLM_TOKENS

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class UsageRow:
    org_id: str | None
    user_id: str | None
    feature: str
    model: str
    input_tokens: int
    output_tokens: int
    cost_usd: float


Sink = Callable[[UsageRow], Awaitable[None]]


@dataclass(frozen=True)
class UsageContext:
    feature: str
    sink: Sink
    org_id: str | None = None
    user_id: str | None = None


_context: contextvars.ContextVar[UsageContext | None] = contextvars.ContextVar("usage", default=None)


def set_usage_context(context: UsageContext) -> contextvars.Token:
    return _context.set(context)


def reset_usage_context(token: contextvars.Token) -> None:
    _context.reset(token)


def estimate_cost(input_tokens: int, output_tokens: int) -> float:
    return round(
        input_tokens * settings.llm_price_input_per_mtok / 1_000_000
        + output_tokens * settings.llm_price_output_per_mtok / 1_000_000,
        6,
    )


async def record_call(model: str, input_tokens: int, output_tokens: int) -> None:
    """Called by the AI client after every successful model call."""
    cost = estimate_cost(input_tokens, output_tokens)
    LLM_TOKENS.labels(direction="input").inc(input_tokens)
    LLM_TOKENS.labels(direction="output").inc(output_tokens)
    LLM_COST.inc(cost)
    context = _context.get()
    if context is None:
        return
    row = UsageRow(context.org_id, context.user_id, context.feature, model,
                   input_tokens, output_tokens, cost)
    try:
        await context.sink(row)
    except Exception:  # noqa: BLE001 - accounting must never break an answer
        log.exception("could not record LLM usage")


def rough_tokens(text: str) -> int:
    """About 4 characters per token: used when a provider reports no usage."""
    return max(1, len(text) // 4)


# ---------------------------------------------------------------------------
# Sinks
# ---------------------------------------------------------------------------

def _row_dict(row: UsageRow) -> dict:
    return {
        "org_id": row.org_id, "user_id": row.user_id, "feature": row.feature, "model": row.model,
        "input_tokens": row.input_tokens, "output_tokens": row.output_tokens, "cost_usd": row.cost_usd,
    }


def supabase_sink(client) -> Sink:
    import asyncio

    async def write(row: UsageRow) -> None:
        await asyncio.to_thread(lambda: client.table("llm_usage").insert(_row_dict(row)).execute())

    return write


def pool_sink(pool) -> Sink:
    async def write(row: UsageRow) -> None:
        async with pool.connection() as conn:
            await conn.execute(
                """insert into llm_usage (org_id, user_id, feature, model, input_tokens, output_tokens, cost_usd)
                   values (%(org_id)s, %(user_id)s, %(feature)s, %(model)s, %(input_tokens)s,
                           %(output_tokens)s, %(cost_usd)s)""",
                _row_dict(row),
            )

    return write


# ---------------------------------------------------------------------------
# Budgets
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class BudgetStatus:
    spent_usd: float
    budget_usd: float

    @property
    def exceeded(self) -> bool:
        return self.spent_usd >= self.budget_usd


class BudgetExceeded(Exception):
    def __init__(self, status: BudgetStatus):
        super().__init__(
            f"This organisation's monthly AI budget (${status.budget_usd:.2f}) has been used "
            f"(${status.spent_usd:.2f} so far). AI features resume next month, or an admin can raise the budget."
        )
        self.status = status


def _status(row: dict | None) -> BudgetStatus | None:
    if not row:
        return None
    return BudgetStatus(float(row["spent_usd"]), float(row["budget_usd"]))


async def budget_status_rest(client, org_id: str) -> BudgetStatus | None:
    import asyncio

    result = await asyncio.to_thread(
        lambda: client.rpc("org_ai_budget_status", {"p_org_id": org_id}).execute()
    )
    rows = result.data or []
    return _status(rows[0] if rows else None)


async def budget_status_pool(pool, org_id: str) -> BudgetStatus | None:
    async with pool.connection() as conn:
        cursor = await conn.execute("select * from org_ai_budget_status(%s)", [org_id])
        return _status(await cursor.fetchone())
