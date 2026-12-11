import { NextResponse } from "next/server";
import { z } from "zod";

import { parseJson } from "@/lib/api/parse";
import { databaseError, forbidden, getViewer } from "@/lib/auth/session";
import { createClient } from "@/lib/supabase/server";

const schema = z.object({
  id: z.string().uuid("A valid submission id is required."),
});

/**
 * Mark a raw submission's redaction as cleared after an admin has reviewed it,
 * recording who cleared it and when. Only submissions the redaction pass
 * flagged for manual review can be cleared — a failed or still-processing
 * one has no redacted text to approve. The redaction guard trigger lets only
 * privileged actors (admins, the service role) change these columns.
 */
export async function POST(request: Request) {
  const viewer = await getViewer();
  if (!viewer?.isAdmin) {
    return forbidden("Admin privilege is required to review ingestion items.");
  }

  const parsed = await parseJson(request, schema);
  if (!parsed.ok) return parsed.response;

  const supabase = await createClient();
  const { data, error } = await supabase
    .from("raw_submissions")
    .update({
      redaction_status: "cleared",
      reviewed_by: viewer.userId,
      reviewed_at: new Date().toISOString(),
    })
    .eq("id", parsed.data.id)
    .eq("redaction_status", "needs_manual_review")
    .select("id");
  if (error) return databaseError("admin ingest", error);
  if (!data || data.length === 0) {
    return NextResponse.json(
      { error: "Only submissions awaiting manual review can be cleared." },
      { status: 409 },
    );
  }

  return NextResponse.json({ ok: true, cleared: true });
}
