import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { SectionShell } from "@/components/layout/SectionShell";
import {
  RedactionReviewPanel,
  type RedactionResult,
} from "@/components/submissions/RedactionReviewPanel";
import { createClient, hasSupabasePublicEnv } from "@/lib/supabase/server";

export const metadata: Metadata = { title: "Submission" };

type PageProps = { params: Promise<{ id: string }> };

import { MOCK_INGESTION_ROWS } from "@/lib/data/mockData";

export default async function SubmissionPage({ params }: PageProps) {
  const { id } = await params;
  const mockRow = MOCK_INGESTION_ROWS.find((r) => r.id === id);

  if (!hasSupabasePublicEnv()) {
    if (!mockRow) notFound();
    const result: RedactionResult = {
      submission_id: mockRow.id,
      redaction_status: mockRow.redactionStatus,
      findings: mockRow.report?.findings ?? [],
      residual_risk: mockRow.report?.residual_risk,
      chunk_count: mockRow.report?.chunk_count,
      reason: mockRow.redactionError,
      redacted_text: mockRow.redactedText,
    };

    return (
      <SectionShell
        eyebrow="Secure ingestion"
        title={mockRow.originalFilename ?? "Raw submission"}
        description={`Uploaded ${new Date(mockRow.createdAt).toLocaleDateString("en-IN")} · ${mockRow.sourceType}`}
      >
        <RedactionReviewPanel result={result} />
      </SectionShell>
    );
  }

  try {
    const supabase = await createClient();

    const { data } = await supabase
      .from("raw_submissions_review")
      .select(
        "id, original_filename, source_type, redaction_status, redaction_report, redacted_text, redaction_error, created_at",
      )
      .eq("id", id)
      .maybeSingle();

    if (!data) {
      if (mockRow) {
        const result: RedactionResult = {
          submission_id: mockRow.id,
          redaction_status: mockRow.redactionStatus,
          findings: mockRow.report?.findings ?? [],
          residual_risk: mockRow.report?.residual_risk,
          chunk_count: mockRow.report?.chunk_count,
          reason: mockRow.redactionError,
          redacted_text: mockRow.redactedText,
        };
        return (
          <SectionShell
            eyebrow="Secure ingestion"
            title={mockRow.originalFilename ?? "Raw submission"}
            description={`Uploaded ${new Date(mockRow.createdAt).toLocaleDateString("en-IN")} · ${mockRow.sourceType}`}
          >
            <RedactionReviewPanel result={result} />
          </SectionShell>
        );
      }
      notFound();
    }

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
      reason: report.reason ?? (data.redaction_error as string | null),
      redacted_text: data.redacted_text as string | null,
    };

    return (
      <SectionShell
        eyebrow="Secure ingestion"
        title={(data.original_filename as string) ?? "Raw submission"}
        description={`Uploaded ${new Date(data.created_at as string).toLocaleDateString("en-IN")} · ${String(
          data.source_type,
        ).replace(/_/g, " ")}`}
      >
        <RedactionReviewPanel result={result} />
      </SectionShell>
    );
  } catch {
    if (!mockRow) notFound();
    const result: RedactionResult = {
      submission_id: mockRow.id,
      redaction_status: mockRow.redactionStatus,
      findings: mockRow.report?.findings ?? [],
      residual_risk: mockRow.report?.residual_risk,
      chunk_count: mockRow.report?.chunk_count,
      reason: mockRow.redactionError,
      redacted_text: mockRow.redactedText,
    };
    return (
      <SectionShell
        eyebrow="Secure ingestion"
        title={mockRow.originalFilename ?? "Raw submission"}
        description={`Uploaded ${new Date(mockRow.createdAt).toLocaleDateString("en-IN")} · ${mockRow.sourceType}`}
      >
        <RedactionReviewPanel result={result} />
      </SectionShell>
    );
  }
}
