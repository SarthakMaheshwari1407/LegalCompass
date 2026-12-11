import "server-only";

import type { RedactionResult } from "@/components/submissions/RedactionReviewPanel";
import { TAB_JOB_STATUSES, type QueueTab } from "@/lib/submissions/queue";
import { createClient } from "@/lib/supabase/server";
import type { JobStage, JobStatus } from "@/types/database.types";

/*
 * Data for the admin ingestion queue. Every query runs with the admin's own
 * session: RLS lets admins read every job and submission, and nobody else
 * reaches these pages (the admin layout and proxy check the role).
 */

export type QueueStats = {
  queued: number;
  running: number;
  waitingReview: number;
  dead: number;
  oldestDueSeconds: number;
};

export type ReviewItem = {
  id: string;
  organizationName: string;
  originalFilename: string | null;
  sourceType: string;
  createdAt: string;
  result: RedactionResult;
};

export type JobRow = {
  id: number;
  stage: JobStage;
  status: JobStatus;
  attempts: number;
  maxAttempts: number;
  lastError: string | null;
  runAfter: string;
  leaseUntil: string | null;
  lockedBy: string | null;
  updatedAt: string;
  requeuedBy: string | null;
  requeuedAt: string | null;
  /** an upload's job, or a post's embed_post job */
  target:
    | { kind: "submission"; id: string; label: string; organizationName: string; rejected: boolean }
    | { kind: "post"; id: string; label: string }
    | { kind: "system"; label: string };
};

type Loaded<T> = { data: T; error: boolean };

const DONE_LIMIT = 25;

async function namesById(table: "organizations" | "profiles", ids: string[]) {
  if (!ids.length) return { names: new Map<string, string>(), error: null };
  const supabase = await createClient();
  const { data, error } =
    table === "organizations"
      ? await supabase.from("organizations").select("id, org_name").in("id", ids)
      : await supabase.from("profiles").select("id, display_name").in("id", ids);
  const names = new Map<string, string>(
    (data ?? []).map((row) => [row.id, "org_name" in row ? row.org_name : row.display_name]),
  );
  return { names, error };
}

const unique = (values: Array<string | null>) =>
  Array.from(new Set(values.filter((value): value is string => Boolean(value))));

export async function getQueueStats(): Promise<Loaded<QueueStats | null>> {
  const supabase = await createClient();
  const { data, error } = await supabase.from("ingestion_queue_stats").select("*").maybeSingle();
  if (error) console.error("getQueueStats:", error);
  return {
    data: data
      ? {
          queued: data.queued,
          running: data.running,
          waitingReview: data.waiting_review,
          dead: data.dead,
          oldestDueSeconds: data.oldest_due_seconds,
        }
      : null,
    error: Boolean(error),
  };
}

/** Submissions whose redaction a person has to check before anything is built. */
export async function getReviewItems(): Promise<Loaded<ReviewItem[]>> {
  const supabase = await createClient();
  const { data, error } = await supabase
    .from("raw_submissions_review")
    .select(
      // No redacted_text: it is fetched (and the view audited) only when an
      // admin opens one item. See /api/admin/submissions/[id]/redaction.
      "id, org_id, original_filename, source_type, redaction_status, redaction_report, redaction_error, created_at",
    )
    .eq("redaction_status", "needs_manual_review")
    .order("created_at", { ascending: true });
  if (error) console.error("getReviewItems:", error);

  const rows = data ?? [];
  const orgs = await namesById("organizations", unique(rows.map((row) => row.org_id)));
  if (orgs.error) console.error("getReviewItems organizations:", orgs.error);

  const items = rows.map((row) => {
    const report = (row.redaction_report ?? {}) as {
      findings?: RedactionResult["findings"];
      residual_risk?: RedactionResult["residual_risk"];
      chunk_count?: number;
      reason?: string | null;
    };
    return {
      id: row.id,
      organizationName: orgs.names.get(row.org_id) ?? "Unknown organization",
      originalFilename: row.original_filename,
      sourceType: row.source_type,
      createdAt: row.created_at,
      result: {
        submission_id: row.id,
        redaction_status: row.redaction_status,
        findings: report.findings ?? [],
        residual_risk: report.residual_risk,
        chunk_count: report.chunk_count,
        reason: report.reason ?? row.redaction_error,
        redacted_text: null,
      },
    };
  });
  return { data: items, error: Boolean(error || orgs.error) };
}

/** Jobs for the In progress, Dead and Recently completed tabs. */
export async function getJobRows(tab: Exclude<QueueTab, "review">): Promise<Loaded<JobRow[]>> {
  const supabase = await createClient();
  let query = supabase
    .from("ingestion_jobs")
    .select(
      "id, submission_id, post_id, stage, status, attempts, max_attempts, last_error, run_after, lease_until, locked_by, updated_at, requeued_by, requeued_at",
    )
    .in("status", TAB_JOB_STATUSES[tab]);
  query =
    tab === "active"
      ? query.order("run_after", { ascending: true })
      : query.order("updated_at", { ascending: false }).limit(tab === "done" ? DONE_LIMIT : 200);
  const { data, error } = await query;
  if (error) console.error("getJobRows:", error);
  const jobs = data ?? [];

  // Labels for what each job works on. Only safe columns: storage_path and
  // extracted_text are never selected by client-facing code.
  const submissionIds = unique(jobs.map((job) => job.submission_id));
  const postIds = unique(jobs.map((job) => (job.submission_id ? null : job.post_id)));
  const [submissions, posts] = await Promise.all([
    submissionIds.length
      ? supabase
          .from("raw_submissions")
          .select("id, org_id, original_filename, redaction_status, reviewed_by")
          .in("id", submissionIds)
      : Promise.resolve({ data: [], error: null }),
    postIds.length
      ? supabase.from("posts").select("id, title").in("id", postIds)
      : Promise.resolve({ data: [], error: null }),
  ]);
  const submissionById = new Map((submissions.data ?? []).map((row) => [row.id, row]));
  const postTitle = new Map((posts.data ?? []).map((row) => [row.id, row.title]));
  const [orgs, people] = await Promise.all([
    namesById("organizations", unique((submissions.data ?? []).map((row) => row.org_id))),
    namesById("profiles", unique(jobs.map((job) => job.requeued_by))),
  ]);
  const lookupError = submissions.error || posts.error || orgs.error || people.error;
  if (lookupError) console.error("getJobRows lookups:", lookupError);

  const rows = jobs.map((job): JobRow => {
    const submission = job.submission_id ? submissionById.get(job.submission_id) : undefined;
    return {
      id: job.id,
      stage: job.stage,
      status: job.status,
      attempts: job.attempts,
      maxAttempts: job.max_attempts,
      lastError: job.last_error,
      runAfter: job.run_after,
      leaseUntil: job.lease_until,
      lockedBy: job.locked_by,
      updatedAt: job.updated_at,
      requeuedBy: job.requeued_by ? (people.names.get(job.requeued_by) ?? "an admin") : null,
      requeuedAt: job.requeued_at,
      target: job.submission_id
        ? {
            kind: "submission",
            id: job.submission_id,
            label: submission?.original_filename ?? "Untitled upload",
            organizationName: orgs.names.get(submission?.org_id ?? "") ?? "Unknown organization",
            // A person turned it down: requeueing would just undo that decision.
            rejected: submission?.redaction_status === "failed" && Boolean(submission.reviewed_by),
          }
        : job.post_id
          ? { kind: "post", id: job.post_id, label: postTitle.get(job.post_id) ?? "Deleted post" }
          : { kind: "system", label: "Retention sweep" },
    };
  });
  return { data: rows, error: Boolean(error || lookupError) };
}
