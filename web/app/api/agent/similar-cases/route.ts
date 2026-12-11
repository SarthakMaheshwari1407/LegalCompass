import { NextResponse } from "next/server";
import { z } from "zod";

import { agentErrorResponse, callAgent } from "@/lib/agent/agentClient";
import { parseJson } from "@/lib/api/parse";

const schema = z.object({
  query: z.string().trim().min(5, "Describe your situation in a sentence or two.").max(4000),
  match_count: z.coerce.number().int().min(1).max(10).default(5),
  filter_sector: z.string().trim().min(1).max(120).optional(),
  exclude_post_id: z.string().uuid().optional(),
});

/** Posts similar to a free-text situation (retrieval + LLM re-rank). */
export async function POST(request: Request) {
  const parsed = await parseJson(request, schema);
  if (!parsed.ok) return parsed.response;

  try {
    const result = await callAgent<Record<string, unknown>>("/similar-cases", {
      body: parsed.data,
    });
    return NextResponse.json(result);
  } catch (error) {
    return agentErrorResponse("similar-cases", error);
  }
}
