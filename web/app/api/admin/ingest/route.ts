import { NextResponse } from "next/server";
import { z } from "zod";

import { parseJson } from "@/lib/api/parse";
import { databaseError, forbidden, getViewer } from "@/lib/auth/session";
import { createClient } from "@/lib/supabase/server";

const schema = z.object({
  id: z.string().uuid("A valid submission id is required."),
});

/**
 * Mark a raw submission's redaction as cleared after an admin has reviewed it.
 * The redaction guard trigger lets only privileged actors (admins, the
 * service role) change redaction_status.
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
    .update({ redaction_status: "cleared" })
    .eq("id", parsed.data.id)
    .select("id, redaction_status");
  if (error) return databaseError("admin ingest", error);
  if (!data || data.length === 0) {
    return NextResponse.json({ error: "That submission does not exist." }, { status: 404 });
  }

  return NextResponse.json({ ok: true, cleared: true });
}
