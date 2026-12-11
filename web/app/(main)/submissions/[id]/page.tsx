import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { SectionShell } from "@/components/layout/SectionShell";
import {
  RedactionReviewPanel,
  type RedactionResult,
} from "@/components/submissions/RedactionReviewPanel";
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
      "id, original_filename, source_type, redaction_status, redaction_report, redacted_text, redaction_error, created_at",
    )
    .eq("id", id)
    .maybeSingle();
  if (error) console.error("SubmissionPage:", error);
  if (!data) notFound();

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
      <RedactionReviewPanel result={result} />
    </SectionShell>
  );
}
