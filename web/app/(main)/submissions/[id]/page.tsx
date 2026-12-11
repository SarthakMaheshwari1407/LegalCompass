import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { SectionShell } from "@/components/layout/SectionShell";
import {
  RedactionReviewPanel,
  type RedactionResult,
} from "@/components/submissions/RedactionReviewPanel";
import { SubmissionProgress } from "@/components/submissions/SubmissionProgress";
import { getViewer } from "@/lib/auth/session";
import { loadSubmissionStatus } from "@/lib/submissions/status";
import { createClient } from "@/lib/supabase/server";

export const metadata: Metadata = { title: "Submission" };

type PageProps = { params: Promise<{ id: string }> };

export default async function SubmissionPage({ params }: PageProps) {
  const { id } = await params;
  const supabase = await createClient();

  // raw_submissions_review is security_invoker: RLS shows an organization only
  // its own submissions, and the view never exposes storage_path or the
  // unredacted extracted_text.
  const { data, error } = await supabase
    .from("raw_submissions_review")
    .select(
      "id, org_id, original_filename, source_type, redaction_status, redaction_report, redacted_text, redaction_error, created_at",
    )
    .eq("id", id)
    .maybeSingle();
  if (error) console.error("SubmissionPage:", error);
  if (!data) notFound();

  const viewer = await getViewer();
  // An admin reading another organization's upload is an audited event.
  if (viewer?.isAdmin && viewer.userId !== data.org_id) {
    const { error: auditError } = await supabase.rpc("record_submission_view", { p_submission_id: id });
    if (auditError) {
      console.error("SubmissionPage audit:", auditError);
      notFound(); // no audit record, no view
    }
  }

  // First render shows the current step; the client component polls from there.
  const progress = viewer ? await loadSubmissionStatus(supabase, id, viewer) : null;
  if (progress && !progress.ok) console.error("SubmissionPage progress:", progress.error);
  const initialStatus = progress?.ok ? progress.status : null;

  const report = (data.redaction_report ?? {}) as {
    findings?: RedactionResult["findings"];
    residual_risk?: RedactionResult["residual_risk"];
    chunk_count?: number;
    reason?: string | null;
  };

  const result: RedactionResult = {
    submission_id: data.id as string,
    redaction_status: data.redaction_status as RedactionResult["redaction_status"],
    findings: report.findings ?? [],
    residual_risk: report.residual_risk,
    chunk_count: report.chunk_count,
    reason: report.reason ?? data.redaction_error,
    redacted_text: data.redacted_text,
  };

  return (
    <SectionShell
      eyebrow="Secure ingestion"
      title={data.original_filename ?? "Raw submission"}
      description={`Uploaded ${new Date(data.created_at as string).toLocaleDateString("en-IN")} · ${String(
        data.source_type,
      ).replace(/_/g, " ")}`}
    >
      {initialStatus ? <SubmissionProgress initial={initialStatus} /> : null}
      <RedactionReviewPanel result={result} />
    </SectionShell>
  );
}
