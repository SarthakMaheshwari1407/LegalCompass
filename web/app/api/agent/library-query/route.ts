import { z } from "zod";

import { agentErrorResponse, streamAgent } from "@/lib/agent/agentClient";
import { guardAgentRequest } from "@/lib/api/agentGuard";
import { parseJson } from "@/lib/api/parse";

const schema = z.object({
  question: z.string().trim().min(5, "Ask a question of at least a few words.").max(2000),
});

/**
 * Ask the whole library. agent-service searches only the posts this viewer
 * may see, verifies every citation, and streams NDJSON events (see
 * lib/library/events.ts), which are passed through unchanged.
 */
export async function POST(request: Request) {
  const parsed = await parseJson(request, schema);
  if (!parsed.ok) return parsed.response;

  const guard = await guardAgentRequest();
  if (!guard.ok) return guard.response;

  try {
    const stream = await streamAgent("/library-query", {
      question: parsed.data.question,
      requester_id: guard.viewer.userId,
    });
    return new Response(stream, {
      headers: {
        "Content-Type": "application/x-ndjson; charset=utf-8",
        "Cache-Control": "no-store",
        "X-Accel-Buffering": "no",
      },
    });
  } catch (error) {
    return agentErrorResponse("library-query", error);
  }
}
