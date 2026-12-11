import "server-only";

import type { SupabaseClient } from "@supabase/supabase-js";

import type { Viewer } from "@/lib/auth/session";
import {
  describeProgress,
  type LatestJob,
  type SubmissionState,
} from "@/lib/submissions/progress";
import type { Database } from "@/types/database.types";

/** What GET /api/submissions/[id]/status returns. */
export type SubmissionStatus = ReturnType<typeof toStatus>;

export type SubmissionStatusResult =
  | { ok: true; status: SubmissionStatus | null }
  | { ok: false; error: unknown };

function toStatus(
  id: string,
  submission: SubmissionState,
  job: (LatestJob & { updated_at: string }) | null,
  viewer: Viewer,
) {
  // While a step is being retried, last_error is internal noise (a rate
  // limit, a timeout). The organization sees it once the step has finally
  // failed, when it explains what to fix; admins always see it.
  const showError = viewer.isAdmin || job?.status === "dead";
  return {
    submission_id: id,
    stage: job?.stage ?? null,
    status: job?.status ?? null,
    attempts: job?.attempts ?? 0,
    max_attempts: job?.max_attempts ?? null,
    last_error: showError ? (job?.last_error ?? null) : null,
    updated_at: job?.updated_at ?? null,
    redaction_status: submission.redaction_status,
    linked_post_id: submission.linked_post_id,
    ...describeProgress(job, submission),
  };
}

/**
 * Where an upload is in the pipeline. Used by the status API and by the
 * submission page's first render, so both show exactly the same thing.
 *
 * Both reads use the viewer's own session, and both views are
 * security_invoker: only the owning organization or an admin gets a row.
 * `status: null` means "no such submission, or not yours".
 */
export async function loadSubmissionStatus(
  supabase: SupabaseClient<Database>,
  id: string,
  viewer: Viewer,
): Promise<SubmissionStatusResult> {
  const [submission, latestJob] = await Promise.all([
    supabase
      .from("raw_submissions_review")
      .select("redaction_status, linked_post_id")
      .eq("id", id)
      .maybeSingle(),
    supabase
      .from("submission_progress")
      .select("stage, status, attempts, max_attempts, last_error, updated_at")
      .eq("submission_id", id)
      .maybeSingle(),
  ]);
  if (submission.error) return { ok: false, error: submission.error };
  if (latestJob.error) return { ok: false, error: latestJob.error };
  if (!submission.data) return { ok: true, status: null };
  return { ok: true, status: toStatus(id, submission.data, latestJob.data, viewer) };
}
