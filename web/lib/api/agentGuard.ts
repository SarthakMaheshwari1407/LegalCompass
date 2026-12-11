import "server-only";

import type { NextResponse } from "next/server";

import { getViewer, unauthorized, type Viewer } from "@/lib/auth/session";

type GuardResult = { ok: true; viewer: Viewer } | { ok: false; response: NextResponse };

/**
 * Gate for every /api/agent/* route: the caller must be signed in, so
 * anonymous visitors can't spend the AI budget.
 *
 * Rate limits and budgets are enforced by agent-service, where every model
 * call passes (app/services/ai_guard.py): a Redis token bucket per user and
 * per organisation (429 with Retry-After), and each organisation's monthly
 * AI budget (402). agentErrorResponse passes those answers through.
 */
export async function guardAgentRequest(): Promise<GuardResult> {
  const viewer = await getViewer();
  if (!viewer) return { ok: false, response: unauthorized() };
  return { ok: true, viewer };
}
