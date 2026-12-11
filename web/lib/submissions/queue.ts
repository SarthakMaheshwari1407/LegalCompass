import type { JobStatus } from "@/types/database.types";

/** The admin ingestion queue's tabs, in display order. */
export const QUEUE_TABS = ["review", "active", "dead", "done"] as const;
export type QueueTab = (typeof QUEUE_TABS)[number];

export const TAB_LABELS: Record<QueueTab, string> = {
  review: "Waiting for review",
  active: "In progress",
  dead: "Dead (failed)",
  done: "Recently completed",
};

/** Which ingestion_jobs statuses each job tab lists. (Review lists submissions.) */
export const TAB_JOB_STATUSES: Record<Exclude<QueueTab, "review">, JobStatus[]> = {
  active: ["queued", "running"],
  dead: ["dead"],
  done: ["succeeded"],
};

/** `?tab=` from the URL; anything unknown falls back to the review tab. */
export function parseTab(value: string | string[] | undefined): QueueTab {
  const tab = Array.isArray(value) ? value[0] : value;
  return (QUEUE_TABS as readonly string[]).includes(tab ?? "") ? (tab as QueueTab) : "review";
}

/** A short age for the stats row: "0s", "45s", "12 min", "3 h", "2 d". */
export function formatAge(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  if (s < 60) return `${s}s`;
  if (s < 3600) return `${Math.floor(s / 60)} min`;
  if (s < 86400) return `${Math.floor(s / 3600)} h`;
  return `${Math.floor(s / 86400)} d`;
}
