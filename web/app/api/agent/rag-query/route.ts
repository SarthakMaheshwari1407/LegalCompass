import { z } from "zod";

import { agentErrorResponse, streamAgent } from "@/lib/agent/agentClient";
import { parseJson } from "@/lib/api/parse";
import { guardAgentRequest } from "@/lib/api/agentGuard";

const schema = z.object({
  post_id: z.string().uuid("post_id must be a valid id."),
  question: z.string().trim().min(3, "Ask a question about this insight.").max(2000),
});

/**
 * Stream an answer about one post. agent-service re-checks that the
 * requester may see the post (it uses an RLS-bypassing key, so it can't rely
 * on our check alone) and answers only from that post's record.
 */
export async function POST(request: Request) {
  const parsed = await parseJson(request, schema);
  if (!parsed.ok) return parsed.response;

  const guard = await guardAgentRequest();
  if (!guard.ok) return guard.response;

  try {
    const stream = await streamAgent("/rag-query", {
      post_id: parsed.data.post_id,
      question: parsed.data.question,
      requester_id: guard.viewer.userId,
    });

    return new Response(stream, {
      headers: {
        "Content-Type": "text/plain; charset=utf-8",
        "Cache-Control": "no-store",
        "X-Accel-Buffering": "no",
      },
    });
  } catch (error) {
    return agentErrorResponse("rag-query", error);
  }
}
