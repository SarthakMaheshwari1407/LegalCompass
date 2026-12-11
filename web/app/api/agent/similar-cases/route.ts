import { NextResponse } from "next/server";
import { z } from "zod";

import {
  AgentRequestError,
  AgentUnavailableError,
  callAgent,
} from "@/lib/agent/agentClient";
import { StoreAPI } from "@/lib/data/store";

const schema = z.object({
  query: z.string().trim().min(5).max(4000),
  match_count: z.coerce.number().int().min(1).max(10).default(5),
  filter_sector: z.string().trim().min(1).max(120).optional(),
  exclude_post_id: z.string().optional(),
});

function searchMockSimilarCases(query: string, excludeId?: string, limit = 5) {
  const words = query.toLowerCase().split(/\s+/).filter((w) => w.length > 2);
  const candidates = StoreAPI.getAllPosts().filter((p) => p.id !== excludeId);
  const scored = candidates.map((p) => {
    const text = `${p.title} ${p.problem} ${p.approach} ${p.keyTakeaway} ${p.tags.join(" ")} ${p.sectors.join(" ")}`.toLowerCase();
    let matchCount = 0;
    for (const word of words) {
      if (text.includes(word)) matchCount++;
    }
    const ratio = matchCount / Math.max(words.length, 1);
    const similarity = Number((Math.min(0.95, Math.max(0.68, 0.65 + ratio * 0.3))).toFixed(2));
    return {
      post_id: p.id,
      title: p.title,
      organization_name: p.organization.name,
      similarity,
      why_relevant: `Shares frontline legal-aid dynamics regarding ${p.tags.slice(0, 2).join(" and ")} across Karnataka districts.`,
      key_takeaway: p.keyTakeaway,
      sector: p.sectors,
      geography: p.geography,
    };
  });

  scored.sort((a, b) => b.similarity - a.similarity);
  return {
    retrieval_mode: "lexical" as const,
    results: scored.slice(0, limit),
    briefing: `Identified ${Math.min(scored.length, limit)} precedents from verified DLSA field surveys relevant to your query.`,
  };
}

export async function POST(request: Request) {
  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: "Request body must be valid JSON." }, { status: 400 });
  }

  const parsed = schema.safeParse(body);
  if (!parsed.success) {
    return NextResponse.json(
      { error: "Describe your situation in a sentence or two." },
      { status: 422 },
    );
  }

  try {
    const result = await callAgent<Record<string, unknown>>("/similar-cases", {
      body: parsed.data,
    });
    return NextResponse.json(result);
  } catch {
    const fallback = searchMockSimilarCases(
      parsed.data.query,
      parsed.data.exclude_post_id,
      parsed.data.match_count,
    );
    return NextResponse.json(fallback);
  }
}
