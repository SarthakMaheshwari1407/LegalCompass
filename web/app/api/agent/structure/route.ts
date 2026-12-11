import { NextResponse } from "next/server";
import { z } from "zod";

import { agentErrorResponse, callAgent } from "@/lib/agent/agentClient";
import { guardAgentRequest } from "@/lib/api/agentGuard";
import { databaseError, forbidden } from "@/lib/auth/session";
import { createClient } from "@/lib/supabase/server";

const SOURCE_HINTS = ["session_notes", "transcript", "slide_deck", "other"] as const;

const schema = z.object({
  raw_text: z
    .string()
    .trim()
    .min(20, "Provide a document or paste at least a paragraph of source material.")
    .max(500_000),
  source_hint: z.enum(SOURCE_HINTS).optional(),
});

// Plain-text formats we can read directly. PDFs and Word files go through the
// raw-upload flow instead, which extracts their text properly AND redacts
// personal data before any of it reaches the structuring model.
const TEXT_EXTENSIONS = new Set(["txt", "md", "csv", "vtt", "srt"]);

async function readInput(request: Request): Promise<{ raw_text?: unknown; source_hint?: unknown } | NextResponse> {
  const contentType = request.headers.get("content-type") ?? "";

  if (contentType.includes("multipart/form-data")) {
    const formData = await request.formData();
    const file = formData.get("file");
    const sourceHint = formData.get("source_hint") ?? undefined;

    if (file instanceof File) {
      const extension = file.name.split(".").pop()?.toLowerCase() ?? "";
      if (!TEXT_EXTENSIONS.has(extension)) {
        return NextResponse.json(
          {
            error:
              "PDF and Word files must go through Raw uploads, which extracts the text and removes personal data first. You can also paste the text here.",
          },
          { status: 415 },
        );
      }
      return { raw_text: await file.text(), source_hint: sourceHint };
    }
    return { raw_text: formData.get("raw_text") ?? undefined, source_hint: sourceHint };
  }

  try {
    return (await request.json()) as { raw_text?: unknown; source_hint?: unknown };
  } catch {
    return NextResponse.json({ error: "Request body must be valid JSON or form-data." }, { status: 400 });
  }
}

/** Turn raw notes into a draft OTR insight (a metered LLM call). */
export async function POST(request: Request) {
  const guard = await guardAgentRequest();
  if (!guard.ok) return guard.response;
  const { viewer } = guard;

  // Only accounts that can actually submit an insight may spend LLM budget.
  const supabase = await createClient();
  const { data: organization, error } = await supabase
    .from("organizations")
    .select("org_name,verified")
    .eq("id", viewer.userId)
    .maybeSingle();
  if (error) return databaseError("structure organization", error);
  if (!viewer.isAdmin && !organization?.verified) {
    return forbidden("A verified organization account is required to use AI structuring.");
  }

  const input = await readInput(request);
  if (input instanceof NextResponse) return input;

  const parsed = schema.safeParse(input);
  if (!parsed.success) {
    return NextResponse.json(
      { error: parsed.error.issues[0]?.message ?? "Invalid request." },
      { status: 422 },
    );
  }

  try {
    const result = await callAgent<{ insight: Record<string, unknown> }>("/structure", {
      body: {
        raw_text: parsed.data.raw_text,
        organization_name: organization?.org_name ?? null,
        source_hint: parsed.data.source_hint ?? null,
      },
    });
    return NextResponse.json(result);
  } catch (agentError) {
    return agentErrorResponse("structure", agentError);
  }
}
