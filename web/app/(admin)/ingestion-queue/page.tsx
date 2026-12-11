import { Clock, Hourglass, Loader2, ShieldAlert, Skull } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";

import { AdminStatCard } from "@/components/admin/AdminStatCard";
import { JobTable } from "@/components/admin/JobTable";
import { ReviewQueue } from "@/components/admin/ReviewQueue";
import { getJobRows, getQueueStats, getReviewItems } from "@/lib/data/ingestionQueue";
import { formatAge, parseTab, QUEUE_TABS, TAB_LABELS } from "@/lib/submissions/queue";

export const metadata: Metadata = { title: "Ingestion queue" };

type PageProps = { searchParams: Promise<{ tab?: string | string[] }> };

export default async function IngestionQueuePage({ searchParams }: PageProps) {
  const tab = parseTab((await searchParams).tab);

  const [stats, review, jobs] = await Promise.all([
    getQueueStats(),
    tab === "review" ? getReviewItems() : null,
    tab === "review" ? null : getJobRows(tab),
  ]);
  const hasError = stats.error || Boolean(review?.error) || Boolean(jobs?.error);
  const s = stats.data;

  return (
    <div className="admin-page">
      <header className="admin-page-header">
        <div>
          <span className="page-eyebrow">OutLawed India operations</span>
          <h1>Ingestion queue</h1>
          <p>
            Every upload passes through extract → redact → structure in the background.
            Check flagged redactions, watch what is running, and requeue jobs that failed.
          </p>
        </div>
      </header>

      {s ? (
        <div className="admin-stat-grid queue-stats">
          <AdminStatCard label="Queued" value={s.queued} icon={Hourglass} />
          <AdminStatCard label="Running" value={s.running} icon={Loader2} />
          <AdminStatCard
            label="Waiting for review"
            value={s.waitingReview}
            icon={ShieldAlert}
            href="/ingestion-queue?tab=review"
            tone={s.waitingReview ? "attention" : "neutral"}
          />
          <AdminStatCard
            label="Dead"
            value={s.dead}
            icon={Skull}
            href="/ingestion-queue?tab=dead"
            tone={s.dead ? "attention" : "neutral"}
          />
          <AdminStatCard
            label="Oldest due job"
            value={formatAge(s.oldestDueSeconds)}
            hint="How long the longest-waiting job has been due. If it keeps growing, check the workers are running."
            icon={Clock}
            tone={s.oldestDueSeconds > 300 ? "attention" : "neutral"}
          />
        </div>
      ) : null}

      <nav className="queue-tabs" aria-label="Queue sections">
        {QUEUE_TABS.map((name) => (
          <Link
            key={name}
            href={`/ingestion-queue?tab=${name}`}
            className={name === tab ? "queue-tab queue-tab-active" : "queue-tab"}
            aria-current={name === tab ? "page" : undefined}
          >
            {TAB_LABELS[name]}
          </Link>
        ))}
      </nav>

      {hasError ? <p className="form-error">Part of the ingestion queue could not be loaded.</p> : null}

      {/* key: remount on tab change so client state starts fresh */}
      {review ? <ReviewQueue key="review" initialItems={review.data} /> : null}
      {jobs && tab !== "review" ? <JobTable key={tab} tab={tab} initialRows={jobs.data} /> : null}
    </div>
  );
}
