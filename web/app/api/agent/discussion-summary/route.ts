import { NextResponse } from "next/server";
import { z } from "zod";

import { agentErrorResponse, callAgent } from "@/lib/agent/agentClient";
import { parseJson } from "@/lib/api/parse";
import { guardAgentRequest } from "@/lib/api/agentGuard";

const schema = z.object({ post_id: z.string().uuid("A valid post id is required.") });

/** Summarise a post's peer reviews and comments. */
export async function POST(request: Request) {
  const parsed = await parseJson(request, schema);
  if (!parsed.ok) return parsed.response;

  const guard = await guardAgentRequest();
  if (!guard.ok) return guard.response;

  try {
    const result = await callAgent<Record<string, unknown>>("/discussion-summary", {
      body: { post_id: parsed.data.post_id, requester_id: guard.viewer.userId },
    });
    return NextResponse.json(result);
  } catch (error) {
    return agentErrorResponse("discussion-summary", error);
  }
}
