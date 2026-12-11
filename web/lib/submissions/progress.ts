import type { JobStage, JobStatus, RedactionStatus } from "@/types/database.types";

/**
 * Where an upload has got to, in the words the organisation sees.
 *
 * Pure (no I/O) so the status API and the step indicator agree, and so the
 * mapping is unit-tested (progress.test.ts).
 */
export type Phase =
  | "uploaded"
  | "extracting"
  | "redacting"
  | "waiting_review"
  | "structuring"
  | "draft_ready"
  /** an upload from before the pipeline: redacted, never structured */
  | "redacted"
  | "failed";

/** The submission's latest ingestion job (a submission_progress row). */
export type LatestJob = {
  stage: JobStage;
  status: JobStatus;
  attempts: number;
  max_attempts: number;
  last_error: string | null;
};

export type SubmissionState = {
  redaction_status: RedactionStatus;
  linked_post_id: string | null;
};

export type Progress = {
  phase: Phase;
  /** for "failed": the step that failed */
  failed_at: Phase | null;
  /** a step failed with a temporary error and will be tried again */
  retrying: boolean;
  /** nothing more will happen without a person acting: stop polling */
  done: boolean;
};

const RUNNING_PHASE: Record<JobStage, Phase> = {
  extract: "extracting",
  redact: "redacting",
  structure: "structuring",
  // embed_post jobs belong to posts and the sweep to nobody: neither is ever
  // part of a submission's progress
  embed_post: "draft_ready",
  retention_sweep: "draft_ready",
};

/** Waiting for review is a resting state: it can take an admin days. */
const RESTING: ReadonlySet<Phase> = new Set(["draft_ready", "redacted", "failed", "waiting_review"]);

function progress(phase: Phase, extra: Partial<Progress> = {}): Progress {
  return { phase, failed_at: null, retrying: false, done: RESTING.has(phase), ...extra };
}

export function describeProgress(job: LatestJob | null, submission: SubmissionState): Progress {
  if (!job) {
    // Uploads made before the job queue existed have no jobs at all.
    switch (submission.redaction_status) {
      case "cleared":
        return progress(submission.linked_post_id ? "draft_ready" : "redacted");
      case "needs_manual_review":
        return progress("waiting_review");
      case "failed":
        return progress("failed");
      default:
        return progress("uploaded", { done: true });
    }
  }

  if (job.status === "dead") {
    return progress("failed", { failed_at: RUNNING_PHASE[job.stage] });
  }
  if (job.status === "waiting_review") return progress("waiting_review");
  if (job.status === "succeeded") {
    // The next stage's job is created in the same transaction, so the only
    // stage that can be the latest AND succeeded is the last one.
    return progress(job.stage === "structure" ? "draft_ready" : RUNNING_PHASE[job.stage]);
  }

  const retrying = job.status === "queued" && job.attempts > 0;
  if (job.stage === "extract" && job.status === "queued" && !retrying) {
    return progress("uploaded");
  }
  return progress(RUNNING_PHASE[job.stage], { retrying });
}

export type StepState = "done" | "current" | "upcoming" | "failed";

const STEPS: { phase: Phase; label: string }[] = [
  { phase: "uploaded", label: "Uploaded" },
  { phase: "extracting", label: "Extracting" },
  { phase: "redacting", label: "Redacting" },
  { phase: "waiting_review", label: "Waiting for review" },
  { phase: "structuring", label: "Structuring" },
  { phase: "draft_ready", label: "Draft ready" },
];

/**
 * The step indicator: Uploaded → Extracting → Redacting → (Waiting for
 * review) → Structuring → Draft ready. The review step only appears while a
 * submission is actually waiting for one.
 */
export function stepsFor(progress: Progress): { label: string; state: StepState }[] {
  const steps = STEPS.filter(
    (step) => step.phase !== "waiting_review" || progress.phase === "waiting_review",
  );
  const activePhase =
    progress.phase === "failed"
      ? progress.failed_at
      : progress.phase === "redacted"
        ? "redacting"
        : progress.phase;
  const active = steps.findIndex((step) => step.phase === activePhase);
  const finished = progress.phase === "draft_ready" || progress.phase === "redacted";

  return steps.map((step, index) => {
    let state: StepState = "upcoming";
    if (index < active) state = "done";
    else if (index === active) {
      if (progress.phase === "failed") state = "failed";
      else state = finished ? "done" : "current";
    }
    return { label: step.label, state };
  });
}
