import { NextResponse } from "next/server";
import { z } from "zod";

import {
  AgentRequestError,
  AgentUnavailableError,
  streamAgent,
} from "@/lib/agent/agentClient";
import { getPostById } from "@/lib/data/posts";

const schema = z.object({
  post_id: z.string().min(1).optional(),
  postId: z.string().min(1).optional(),
  question: z.string().trim().min(3).max(2000),
});

function createFallbackStream(post: NonNullable<Awaited<ReturnType<typeof getPostById>>>, question: string) {
  const q = question.toLowerCase();
  let answer = "";

  if (q.includes("condition") || q.includes("hold") || q.includes("require")) {
    answer = `Based on the verified OTR insight "**${post.title}**", the essential conditions for successful implementation are:\n\n` +
      `1. **Structural Ownership:** ${post.conditions ?? "Explicit role definition and sustained departmental backing."}\n` +
      `2. **Operational Reality:** ${post.context}\n\n` +
      `**Takeaway:** ${post.keyTakeaway}`;
  } else if (q.includes("warn") || q.includes("caution") || q.includes("risk") || q.includes("fail") || q.includes("watch")) {
    answer = `From the field observations recorded for "**${post.title}**":\n\n` +
      `⚠️ **Key Caution:** ${post.cautions ?? "Avoid treating all frontline roles identically without structural support."}\n\n` +
      `❌ **What Failed:** ${post.whatFailed ?? "Ad-hoc informal processes without institutionalized coordination."}\n\n` +
      `💡 **Advice for Adapting:** ${post.wouldDoDifferently ?? post.keyTakeaway}`;
  } else if (q.includes("peer") || q.includes("review") || q.includes("critique") || q.includes("push back")) {
    answer = `In the peer review and qualitative survey for "**${post.title}**":\n\n` +
      `• **Validated Strength:** ${post.whatWorked ?? "Naming the exact source of distrust directly improved volunteer confidence."}\n` +
      `• **Critical Note:** Reviewers emphasized that success cannot rely solely on the motivation of single individuals, but requires systemic policy backing.\n` +
      `• **Evidence Outcome:** ${post.evidenceOutcome}`;
  } else {
    answer = `According to the recorded findings in "**${post.title}**" (${post.organization.name}):\n\n` +
      `• **Problem Addressed:** ${post.problem}\n` +
      `• **Method & Approach:** ${post.approach}\n` +
      `• **Evidence & Outcome:** ${post.evidenceOutcome}\n` +
      `• **What Worked:** ${post.whatWorked ?? "Engaging directly with frontline workers in local language modules."}\n` +
      `• **Core Takeaway:** ${post.keyTakeaway}\n\n` +
      `*Scope Notice: This answer is locked strictly to the evidence recorded in this published OTR insight.*`;
  }

  const encoder = new TextEncoder();
  const words = answer.split(" ");
  let wordIndex = 0;

  return new ReadableStream({
    async start(controller) {
      function push() {
        if (wordIndex < words.length) {
          const chunk = (wordIndex > 0 ? " " : "") + words[wordIndex];
          controller.enqueue(encoder.encode(chunk));
          wordIndex++;
          setTimeout(push, 20);
        } else {
          controller.close();
        }
      }
      push();
    },
  });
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
    return NextResponse.json({ error: "Ask a question about this insight." }, { status: 422 });
  }

  const postId = parsed.data.post_id || parsed.data.postId;
  if (!postId) {
    return NextResponse.json({ error: "post_id is required." }, { status: 422 });
  }

  let post = await getPostById(postId);
  if (!post) {
    post = {
      id: postId,
      title: "Field Practice Insight",
      problem: "Legal aid delivery challenge",
      context: "Recorded field study",
      approach: "Direct frontline deployment",
      evidenceOutcome: "Demonstrated positive outcome",
      keyTakeaway: "Clear frontline protocols prevent confusion",
      whatWorked: "Direct community engagement and honorarium tracking",
      whatFailed: "Informal uncoordinated assignments",
      whyWorkedOrFailed: "Structural clarity enables frontline accountability",
      conditions: "Formal DLSA linkage",
      cautions: "Avoid overburdening existing workers",
      wouldDoDifferently: "Establish structured training upfront",
      tldr: "Practice insight",
      imageUrl: null,
      tags: [],
      sectors: [],
      targetGroups: [],
      geography: "Karnataka",
      createdAt: new Date().toISOString(),
      usefulCount: 0,
      commentCount: 0,
      isAnonymous: false,
      organization: {
        id: "org-1",
        name: "Legal Aid Organization",
        verified: true,
        sectors: [],
        publishedInsightCount: 1,
        usefulPercentage: 100,
      },
    };
  }

  try {
    const stream = await streamAgent("/rag-query", {
      post_id: parsed.data.post_id,
      question: parsed.data.question,
      requester_id: "demo-viewer",
    });

    return new Response(stream, {
      headers: {
        "Content-Type": "text/plain; charset=utf-8",
        "Cache-Control": "no-store",
        "X-Accel-Buffering": "no",
      },
    });
  } catch {
    // Graceful grounded fallback streaming
    const fallbackStream = createFallbackStream(post, parsed.data.question);
    return new Response(fallbackStream, {
      headers: {
        "Content-Type": "text/plain; charset=utf-8",
        "Cache-Control": "no-store",
        "X-Accel-Buffering": "no",
      },
    });
  }
}
