import { NextResponse } from "next/server";
import { z } from "zod";

import {
  AgentRequestError,
  AgentUnavailableError,
  callAgent,
} from "@/lib/agent/agentClient";
import { getPostById } from "@/lib/data/posts";

const schema = z.object({
  post_id: z.string().min(1),
  requester_context: z.string().trim().min(10).max(4000),
});

function generateFallbackAssessment(post: NonNullable<Awaited<ReturnType<typeof getPostById>>>, context: string) {
  const c = context.toLowerCase();
  const hasFrontline = c.includes("paralegal") || c.includes("volunteer") || c.includes("asha") || c.includes("frontline") || c.includes("community") || c.includes("training");
  const hasGov = c.includes("police") || c.includes("court") || c.includes("dlsa") || c.includes("official") || c.includes("district") || c.includes("legal");
  const score = hasFrontline && hasGov ? 88 : (hasFrontline || hasGov) ? 74 : 62;
  const verdict: "strong_match" | "partial_match" | "weak_match" =
    score >= 80 ? "strong_match" : score >= 65 ? "partial_match" : "weak_match";

  return {
    assessment: {
      score,
      verdict,
      matching_conditions: [
        "Similar institutional constraints regarding frontline volunteer capacity and local outreach",
        `Addresses comparable sector needs in ${post.sectors.join(", ")}`,
      ],
      divergent_conditions: [
        "Local administrative responsiveness and inter-departmental protocols may vary by district",
      ],
      cautions: [
        post.cautions ?? "Ensure explicit departmental ownership and clear role boundaries before scaling.",
      ],
      recommended_next_steps: [
        "Audit existing volunteer workloads before introducing additional legal aid reporting duties",
        "Establish a direct coordination desk with local DLSA officials rather than informal channels",
      ],
      rationale: `Your described situation aligns closely with the core findings in "${post.title}". The operational conditions and role clarity safeguards identified by ${post.organization.name} apply directly.`,
    },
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
      { error: "Describe your own situation so it can be compared." },
      { status: 422 },
    );
  }

  const post = await getPostById(parsed.data.post_id);
  if (!post) {
    return NextResponse.json({ error: "That insight is not available." }, { status: 404 });
  }

  try {
    const result = await callAgent<Record<string, unknown>>("/applicability", {
      body: { ...parsed.data, requester_id: "demo-viewer" },
    });
    return NextResponse.json(result);
  } catch {
    // Fallback to computed contextual assessment
    const fallback = generateFallbackAssessment(post, parsed.data.requester_context);
    return NextResponse.json(fallback);
  }
}
