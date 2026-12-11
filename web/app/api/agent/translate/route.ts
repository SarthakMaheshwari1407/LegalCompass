import { NextResponse } from "next/server";
import { z } from "zod";

import { agentErrorResponse, callAgent } from "@/lib/agent/agentClient";
import { parseJson } from "@/lib/api/parse";
import { getViewer } from "@/lib/auth/session";

const schema = z.object({ post_id: z.string().uuid("A valid OTR insight is required.") });

export type KannadaTranslation = {
  title: string;
  problem: string;
  context: string;
  approach: string;
  evidence_outcome: string;
  key_takeaway: string;
  what_worked: string | null;
  what_failed: string | null;
  why_worked_or_failed: string | null;
  conditions: string | null;
  cautions: string | null;
  would_do_differently: string | null;
  tldr: string | null;
};

type TranslateResult = {
  post_id: string;
  language_code: string;
  language_name: string;
  cached: boolean;
  translation: KannadaTranslation;
};

/**
 * Kannada translation of a post. agent-service checks visibility, then
 * returns the cached translation or creates (and caches) a new one.
 */
export async function POST(request: Request) {
  const parsed = await parseJson(request, schema);
  if (!parsed.ok) return parsed.response;

  const viewer = await getViewer();

  try {
    const result = await callAgent<TranslateResult>("/translate", {
      body: { post_id: parsed.data.post_id, requester_id: viewer?.userId ?? null },
    });
    return NextResponse.json(result);
  } catch (error) {
    return agentErrorResponse("translate", error);
  }
}
