import "server-only";

import { NextResponse } from "next/server";

import { getViewer, unauthorized, type Viewer } from "@/lib/auth/session";
import { createClient } from "@/lib/supabase/server";

const WINDOW_SECONDS = 60;

function requestsPerMinute() {
  const configured = Number(process.env.AGENT_RATE_LIMIT_PER_MINUTE);
  return Number.isInteger(configured) && configured > 0 ? configured : 20;
}

type GuardResult = { ok: true; viewer: Viewer } | { ok: false; response: NextResponse };

/**
 * Gate for every /api/agent/* route — each one spends paid LLM tokens.
 *
 * 1. The caller must be signed in (anonymous visitors can't spend budget).
 * 2. A per-user fixed-window limit (AGENT_RATE_LIMIT_PER_MINUTE, default 20)
 *    is counted in Postgres by check_rate_limit, so it holds across several
 *    web server instances. Over the limit → 429 with a Retry-After header.
 */
export async function guardAgentRequest(): Promise<GuardResult> {
  const viewer = await getViewer();
  if (!viewer) return { ok: false, response: unauthorized() };

  const supabase = await createClient();
  const { data, error } = await supabase
    .rpc("check_rate_limit", {
      p_bucket: "agent",
      p_limit: requestsPerMinute(),
      p_window_seconds: WINDOW_SECONDS,
    })
    .single();

  if (error || !data) {
    // Fail closed: if we can't count, we don't spend.
    console.error("guardAgentRequest: rate limit check failed", error);
    return {
      ok: false,
      response: NextResponse.json(
        { error: "The AI service is not available right now. Please try again later." },
        { status: 503 },
      ),
    };
  }

  if (!data.allowed) {
    return {
      ok: false,
      response: NextResponse.json(
        { error: "Too many AI requests. Please wait a moment and try again." },
        { status: 429, headers: { "Retry-After": String(data.retry_after_seconds) } },
      ),
    };
  }

  return { ok: true, viewer };
}
