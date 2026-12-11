import { NextResponse } from "next/server";
import { z } from "zod";

import { databaseError, forbidden, getViewer } from "@/lib/auth/session";
import { createClient } from "@/lib/supabase/server";

type RouteContext = { params: Promise<{ id: string }> };

const NOT_FOUND = { error: "That submission does not exist." };

/**
 * The redacted text and report of one submission, for an admin reviewing it.
 *
 * The queue page doesn't send redacted text for every item up front: an
 * admin sees an upload's contents only by opening it here, and each opening
 * is written to the audit log (record_submission_view) before the text is
 * returned. If the audit write fails, nothing is shown.
 */
export async function GET(_request: Request, { params }: RouteContext) {
  const viewer = await getViewer();
  if (!viewer?.isAdmin) return forbidden("Admin privilege is required.");

  const { id } = await params;
  if (!z.string().uuid().safeParse(id).success) {
    return NextResponse.json(NOT_FOUND, { status: 404 });
  }

  const supabase = await createClient();
  const { data, error } = await supabase
    .from("raw_submissions_review")
    .select("id, redaction_status, redaction_report, redacted_text, redaction_error")
    .eq("id", id)
    .maybeSingle();
  if (error) return databaseError("admin redaction GET", error);
  if (!data) return NextResponse.json(NOT_FOUND, { status: 404 });

  const { error: auditError } = await supabase.rpc("record_submission_view", { p_submission_id: id });
  if (auditError) return databaseError("admin redaction audit", auditError);

  const report = (data.redaction_report ?? {}) as {
    findings?: unknown[];
    residual_risk?: string;
    chunk_count?: number;
    reason?: string | null;
  };
  return NextResponse.json({
    submission_id: data.id,
    redaction_status: data.redaction_status,
    findings: report.findings ?? [],
    residual_risk: report.residual_risk,
    chunk_count: report.chunk_count,
    reason: report.reason ?? data.redaction_error,
    redacted_text: data.redacted_text,
  });
}
