import { NextResponse } from "next/server";
import { z } from "zod";

import { agentErrorResponse, callAgent } from "@/lib/agent/agentClient";
import { parseJson } from "@/lib/api/parse";
import { guardAgentRequest } from "@/lib/api/agentGuard";

const schema = z.object({
  post_id: z.string().uuid("post_id must be a valid id."),
  requester_context: z
    .string()
    .trim()
    .min(10, "Describe your own situation so it can be compared.")
    .max(4000),
});

/** How well a post's approach applies to the caller's own situation. */
export async function POST(request: Request) {
  const parsed = await parseJson(request, schema);
  if (!parsed.ok) return parsed.response;

  const guard = await guardAgentRequest();
  if (!guard.ok) return guard.response;

  try {
    const result = await callAgent<Record<string, unknown>>("/applicability", {
      body: { ...parsed.data, requester_id: guard.viewer.userId },
    });
    return NextResponse.json(result);
  } catch (error) {
    return agentErrorResponse("applicability", error);
  }
}
