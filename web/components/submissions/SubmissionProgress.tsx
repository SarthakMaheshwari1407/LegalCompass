"use client";

import { AlertTriangle, Check, Circle, Loader2, X } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { stepsFor } from "@/lib/submissions/progress";
import type { SubmissionStatus } from "@/lib/submissions/status";

const POLL_MS = 2000;

const ICONS = {
  done: <Check size={14} aria-hidden="true" />,
  current: <Loader2 size={14} className="spin" aria-hidden="true" />,
  upcoming: <Circle size={10} aria-hidden="true" />,
  failed: <X size={14} aria-hidden="true" />,
};

/**
 * Live progress of one upload through the pipeline.
 *
 * Polls the status API every 2 seconds until the upload reaches a resting
 * state (draft ready, failed, or waiting for an admin), then refreshes the
 * server-rendered parts of the page (the redaction report) once.
 */
export function SubmissionProgress({ initial }: { initial: SubmissionStatus }) {
  const router = useRouter();
  const [status, setStatus] = useState(initial);
  const [failedPolls, setFailedPolls] = useState(0);

  useEffect(() => {
    if (status.done) return;
    let cancelled = false;

    // One timer per render: each poll's result (or failure) updates state,
    // which re-runs this effect and schedules the next poll.
    const timer = setTimeout(async () => {
      try {
        const response = await fetch(`/api/submissions/${status.submission_id}/status`, {
          cache: "no-store",
        });
        if (!response.ok) throw new Error(`status ${response.status}`);
        const next = (await response.json()) as SubmissionStatus;
        if (cancelled) return;
        setFailedPolls(0);
        setStatus(next);
        if (next.done) router.refresh();
      } catch {
        if (!cancelled) setFailedPolls((count) => count + 1);
      }
    }, POLL_MS);

    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [status, failedPolls, router]);

  const steps = stepsFor(status);

  return (
    <section className="submission-progress" aria-live="polite">
      <ol className="progress-steps">
        {steps.map((step) => (
          <li key={step.label} className={`progress-step progress-${step.state}`}>
            <span className="progress-icon">{ICONS[step.state]}</span>
            {step.label}
          </li>
        ))}
      </ol>

      {status.retrying ? (
        <p className="progress-note">
          A temporary problem interrupted this step, so it will be tried again
          {status.max_attempts ? ` (attempt ${status.attempts + 1} of ${status.max_attempts})` : ""}.
        </p>
      ) : null}

      {status.phase === "waiting_review" ? (
        <p className="progress-note">
          The redaction flagged something a person should check. An admin will
          review it before a draft is built; reload this page to see the result.
        </p>
      ) : null}

      {status.phase === "failed" ? (
        <p className="form-error" role="alert">
          <AlertTriangle size={13} aria-hidden="true" /> This upload could not be processed
          {status.last_error ? `: ${status.last_error}` : "."}
        </p>
      ) : null}

      {status.phase === "draft_ready" && status.linked_post_id ? (
        <p className="progress-note">
          A draft insight was written from this upload.{" "}
          <Link href={`/posts/${status.linked_post_id}`}>Open the draft</Link> to review
          and edit it before submitting it for moderation.
        </p>
      ) : null}

      {failedPolls >= 3 ? (
        <p className="progress-note">Lost contact with the server; still trying…</p>
      ) : null}
    </section>
  );
}
