"use client";

import { Check, RotateCcw } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { Button } from "@/components/ui/Button";
import type { JobRow } from "@/lib/data/ingestionQueue";
import type { QueueTab } from "@/lib/submissions/queue";

const EMPTY: Record<Exclude<QueueTab, "review">, { title: string; body: string }> = {
  active: { title: "Nothing in progress", body: "Queued and running jobs appear here." },
  dead: {
    title: "No dead jobs",
    body: "Jobs that failed permanently, or ran out of retries, appear here for a requeue.",
  },
  done: { title: "Nothing completed yet", body: "The 25 most recently finished jobs appear here." },
};

const when = (iso: string) =>
  new Date(iso).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" });

/** Ingestion jobs for the In progress, Dead and Recently completed tabs. */
export function JobTable({ tab, initialRows }: { tab: Exclude<QueueTab, "review">; initialRows: JobRow[] }) {
  const router = useRouter();
  const [rows, setRows] = useState(initialRows);
  const [busyId, setBusyId] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function requeue(job: JobRow) {
    setBusyId(job.id);
    setError(null);
    try {
      const response = await fetch("/api/admin/jobs/requeue", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ job_id: job.id }),
      });
      const payload = (await response.json()) as { ok?: boolean; error?: string };
      if (!response.ok || !payload.ok) throw new Error(payload.error ?? "The job could not be requeued.");
      setRows((current) => current.filter((row) => row.id !== job.id));
      router.refresh(); // update the stats row
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "The job could not be requeued.");
    } finally {
      setBusyId(null);
    }
  }

  if (!rows.length) {
    return (
      <div className="quiet-state">
        <Check size={28} aria-hidden="true" />
        <h2>{EMPTY[tab].title}</h2>
        <p>{EMPTY[tab].body}</p>
      </div>
    );
  }

  return (
    <div className="ingestion-list">
      {error ? <p className="form-error" role="alert">{error}</p> : null}

      {rows.map((job) => {
        const retrying = job.status === "queued" && job.attempts > 0;
        return (
          <article className="ingestion-row" key={job.id}>
            <div className="ingestion-row-meta">
              <span className={`status-label job-status-${job.status}`}>
                {retrying ? "retrying" : job.status}
              </span>
              <span className="job-stage">{job.stage.replace("_", " ")}</span>
              <span>
                attempt {job.attempts} of {job.maxAttempts}
              </span>
              <span>job #{job.id}</span>
            </div>

            <h2>
              {job.target.kind === "post" ? (
                <Link href={`/posts/${job.target.id}`}>{job.target.label}</Link>
              ) : (
                job.target.label
              )}
            </h2>
            <p className="ingestion-source">
              {job.target.kind === "submission"
                ? job.target.organizationName
                : job.target.kind === "post"
                  ? "Approved post (embedding)"
                  : "Removes raw files and extracted text after the retention period"}
            </p>

            <dl className="job-facts">
              {job.status === "running" && job.leaseUntil ? (
                <>
                  <dt>Worker</dt>
                  <dd>
                    {job.lockedBy} · lease until {when(job.leaseUntil)}
                  </dd>
                </>
              ) : null}
              {job.status === "queued" ? (
                <>
                  <dt>Due</dt>
                  <dd>{when(job.runAfter)}</dd>
                </>
              ) : null}
              {job.status !== "queued" && job.status !== "running" ? (
                <>
                  <dt>{job.status === "dead" ? "Failed" : "Finished"}</dt>
                  <dd>{when(job.updatedAt)}</dd>
                </>
              ) : null}
              {job.lastError ? (
                <>
                  <dt>Last error</dt>
                  <dd className="job-error">{job.lastError}</dd>
                </>
              ) : null}
              {job.requeuedAt ? (
                <>
                  <dt>Requeued</dt>
                  <dd>
                    {when(job.requeuedAt)} by {job.requeuedBy}
                  </dd>
                </>
              ) : null}
            </dl>

            {job.status === "dead" ? (
              <div className="ingestion-actions">
                {job.target.kind === "submission" && job.target.rejected ? (
                  <span className="job-note">Rejected in review: not requeueable.</span>
                ) : (
                  <Button
                    type="button"
                    variant="secondary"
                    onClick={() => void requeue(job)}
                    disabled={busyId === job.id}
                  >
                    <RotateCcw size={15} aria-hidden="true" />
                    {busyId === job.id ? "Requeueing…" : "Requeue"}
                  </Button>
                )}
              </div>
            ) : null}
          </article>
        );
      })}
    </div>
  );
}
