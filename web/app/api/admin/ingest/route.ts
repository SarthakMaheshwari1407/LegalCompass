import { NextResponse } from "next/server";
import { z } from "zod";

import { parseJson } from "@/lib/api/parse";
import { databaseError, forbidden, getViewer } from "@/lib/auth/session";
import { createClient } from "@/lib/supabase/server";

const schema = z.discriminatedUnion("decision", [
  z.object({
    id: z.string().uuid("A valid submission id is required."),
    decision: z.literal("approve"),
  }),
  z.object({
    id: z.string().uuid("A valid submission id is required."),
    decision: z.literal("reject"),
    reason: z
      .string()
      .trim()
      .min(5, "Say why it is rejected, so the organization knows what to fix.")
      .max(1000),
  }),
]);

/**
 * An admin's decision on a submission whose redaction needs a human check.
 *
 * - approve: the redaction is cleared. A trigger queues the structure job in
 *   the same transaction, so the worker builds the draft post next.
 * - reject: the submission is marked failed with the reason. A trigger
 *   closes its waiting redact job, recording the reason there too.
 *
 * Both record who decided and when. Only submissions still waiting for
 * review can be decided (409 otherwise), so a double click or two admins at
 * once can't decide twice. The redaction guard trigger lets only admins and
 * the service role change these columns.
 */
export async function POST(request: Request) {
  const viewer = await getViewer();
  if (!viewer?.isAdmin) {
    return forbidden("Admin privilege is required to review ingestion items.");
  }

  const parsed = await parseJson(request, schema);
  if (!parsed.ok) return parsed.response;
  const input = parsed.data;

  const decision =
    input.decision === "approve"
      ? { redaction_status: "cleared" as const, redaction_error: null }
      : { redaction_status: "failed" as const, redaction_error: input.reason };

  const supabase = await createClient();
  const { data, error } = await supabase
    .from("raw_submissions")
    .update({ ...decision, reviewed_by: viewer.userId, reviewed_at: new Date().toISOString() })
    .eq("id", input.id)
    .eq("redaction_status", "needs_manual_review")
    .select("id");
  if (error) return databaseError("admin ingest", error);
  if (!data || data.length === 0) {
    return NextResponse.json(
      { error: "This submission is no longer waiting for review." },
      { status: 409 },
    );
  }

  return NextResponse.json({ ok: true, decision: input.decision });
}
