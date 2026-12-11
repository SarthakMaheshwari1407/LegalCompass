import type { Metadata } from "next";

import { IngestionQueueTable, type IngestionRow } from "@/components/admin/IngestionQueueTable";
import { createClient } from "@/lib/supabase/server";

export const metadata: Metadata = { title: "Ingestion queue" };

export default async function IngestionQueuePage() {
  const supabase = await createClient();
  const { data, error } = await supabase
    .from("raw_submissions_review")
    .select(
      "id, org_id, original_filename, source_type, redaction_status, redaction_report, redacted_text, redaction_error, created_at",
    )
    .in("redaction_status", ["needs_manual_review", "processing", "failed"])
    .order("created_at", { ascending: true });
  if (error) console.error("IngestionQueuePage:", error);

  const submissions = data ?? [];
  const orgIds = Array.from(new Set(submissions.map((row) => row.org_id).filter((id): id is string => Boolean(id))));
  const { data: orgs, error: orgError } = orgIds.length
    ? await supabase.from("organizations").select("id, org_name").in("id", orgIds)
    : { data: [], error: null };
  if (orgError) console.error("IngestionQueuePage organizations:", orgError);
  const hasError = Boolean(error || orgError);

  const orgNames = new Map((orgs ?? []).map((org) => [org.id, org.org_name]));
  const rows: IngestionRow[] = submissions.map((row) => ({
    id: row.id as string,
    organizationName: orgNames.get(row.org_id as string) ?? "Unknown organization",
    originalFilename: row.original_filename ?? null,
    sourceType: row.source_type ?? "other",
    redactionStatus: row.redaction_status as IngestionRow["redactionStatus"],
    redactedText: row.redacted_text ?? null,
    redactionError: row.redaction_error ?? null,
    createdAt: row.created_at as string,
    report: (row.redaction_report ?? {}) as IngestionRow["report"],
  }));

  return (
    <div className="admin-page">
      <header className="admin-page-header">
        <div>
          <span className="page-eyebrow">OutLawed India operations</span>
          <h1>Ingestion queue</h1>
          <p>
            Confirm redactions on raw session material before an insight is built
            from it. This is the step before post moderation, not a substitute for it.
          </p>
        </div>
        <strong>{rows.length} waiting</strong>
      </header>

      {hasError ? <p className="form-error">The ingestion queue could not be loaded.</p> : null}
      <IngestionQueueTable initialRows={rows} />
    </div>
  );
}
