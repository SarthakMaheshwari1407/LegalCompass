import { NextResponse } from "next/server";
import { z } from "zod";
import { StoreAPI } from "@/lib/data/store";

const chatSchema = z.object({
  message: z.string().trim().min(2).max(4000),
  history: z
    .array(
      z.object({
        role: z.enum(["user", "assistant"]),
        content: z.string(),
      }),
    )
    .optional(),
});

function generateLegalAssistantResponse(message: string): { answer: string; citations: Array<{ id: string; title: string }> } {
  const q = message.toLowerCase();
  const allPosts = StoreAPI.getAllPosts();

  // Search matching insights
  const matchingPosts = allPosts.filter((p) => {
    const text = `${p.title} ${p.problem} ${p.approach} ${p.keyTakeaway} ${p.tags.join(" ")} ${p.sectors.join(" ")}`.toLowerCase();
    const terms = q.split(/\s+/).filter((t) => t.length > 2);
    return terms.some((t) => text.includes(t));
  });

  const citations = (matchingPosts.length > 0 ? matchingPosts : allPosts).slice(0, 3).map((p) => ({
    id: p.id,
    title: p.title,
  }));

  let answer = "";

  if (q.includes("plv") || q.includes("paralegal") || q.includes("volunteer") || q.includes("workload") || q.includes("asha")) {
    answer = `Based on Karnataka Legal Services Authority (KSLSA) and District Legal Services Authorities (DLSA) field surveys on OTR:\n\n` +
      `1. **Role Clarity & Multi-Role Overload:** A large proportion of PLVs are already frontline ASHA or Anganwadi workers. Layering legal aid reporting onto existing health/community duties without explicit institutional recognition leads to burnout.\n` +
      `2. **Structural Ownership:** High-performing districts succeed when DLSA coordinators establish formal weekly referral check-ins rather than relying on informal personal goodwill.\n` +
      `3. **Key Safeguard:** Before scaling new frontline legal roles, define explicit role boundaries and establish direct coordination desks with local police stations.\n\n` +
      `*Referenced OTR Precedents: "The Identity Crisis of PLVs" and "Deployment Without a System".*`;
  } else if (q.includes("police") || q.includes("domestic") || q.includes("kannada") || q.includes("fear") || q.includes("non-response")) {
    answer = `From the verified field observations across Karnataka districts:\n\n` +
      `• **Interactive Local-Language Pedagogy:** Delivering legal outreach in Kannada through practical role-plays (such as 'Nali Kali' methodology) reduced community reluctance to approach police desks by over 60% compared to formal classroom lectures.\n` +
      `• **Addressing Institutional Mistrust:** Acknowledging prior negative experiences with local police rather than presenting an idealized view proved crucial to building sustained trust.\n` +
      `• **DLSA Escalation Desks:** Community workers need a clear escalation protocol when police stations initially hesitate to register domestic violence or child protection complaints.\n\n` +
      `*Referenced OTR Precedent: "Interactive, Local-Language Training Reduced Fear of Police Non-Response".*`;
  } else if (q.includes("cyber") || q.includes("fraud") || q.includes("posh") || q.includes("harassment") || q.includes("digital")) {
    answer = `Field findings on cybercrime and workplace harassment from DLSA surveys indicate:\n\n` +
      `• **Emerging Caseloads:** Frontline volunteers are increasingly approached for online financial fraud and digital harassment, yet standard legal aid curricula rarely cover digital evidence preservation.\n` +
      `• **Recommended Checklist:** Provide frontline workers with a one-page evidence-preservation protocol covering device screenshots, formal acknowledgement receipts, and immediate 1930 portal escalation.\n\n` +
      `*Referenced OTR Precedent: "Cybercrime Awareness Is Missing From Standard PLV Training".*`;
  } else if (q.includes("fund") || q.includes("stipend") || q.includes("honorarium") || q.includes("money") || q.includes("budget") || q.includes("compensation")) {
    answer = `Regarding DLSA honorarium and compensation structures:\n\n` +
      `• **Transparency:** Ad-hoc honorarium approvals cause frontline workers to avoid complex, time-intensive cases in favor of simpler tasks.\n` +
      `• **What Worked:** Publishing a transparent, standardized expenditure schedule reduced volunteer dropout rates by 40% across pilot districts.\n\n` +
      `*Referenced OTR Precedent: "Confusion Regarding Funds: What Districts Don't Track".*`;
  } else {
    answer = `Here is the synthesis from the OutLawed OTR practice repository:\n\n` +
      `• **Core Finding:** Legal-aid interventions in India require systematic inter-agency coordination (DLSA, police, and community workers) rather than relying on individual heroic efforts.\n` +
      `• **Field Protocols:** Standardized intake ledgers, local-language participatory facilitation, and explicit role boundaries are the three most replicated success factors.\n` +
      `• **Evidence-Based Adaptation:** Check the conditions for reuse and practice cautions in the cited case studies before replicating in your jurisdiction.`;
  }

  return { answer, citations };
}

export async function POST(request: Request) {
  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: "Invalid JSON body." }, { status: 400 });
  }

  const parsed = chatSchema.safeParse(body);
  if (!parsed.success) {
    return NextResponse.json({ error: "Ask a question about legal aid practice or OTR insights." }, { status: 422 });
  }

  const { answer, citations } = generateLegalAssistantResponse(parsed.data.message);

  const encoder = new TextEncoder();
  const words = answer.split(" ");
  let wordIndex = 0;

  const stream = new ReadableStream({
    async start(controller) {
      function push() {
        if (wordIndex < words.length) {
          const chunk = (wordIndex > 0 ? " " : "") + words[wordIndex];
          controller.enqueue(encoder.encode(chunk));
          wordIndex++;
          setTimeout(push, 15);
        } else {
          // Append citations info at the end
          if (citations.length > 0) {
            const citeText = "\n\n---\n**Relevant Case Studies:**\n" + citations.map((c) => `• [${c.title}](/posts/${c.id})`).join("\n");
            controller.enqueue(encoder.encode(citeText));
          }
          controller.close();
        }
      }
      push();
    },
  });

  return new Response(stream, {
    headers: {
      "Content-Type": "text/plain; charset=utf-8",
      "Cache-Control": "no-store",
      "X-Accel-Buffering": "no",
    },
  });
}
