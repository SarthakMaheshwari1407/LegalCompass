"use client";

import { Bookmark, BookmarkCheck, HelpCircle, ThumbsDown, ThumbsUp } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";

import type { FeedbackSummary, FeedbackValue } from "@/lib/data/discussion";
import { cn } from "@/lib/utils";

const OPTIONS: Array<{
  value: FeedbackValue;
  label: string;
  icon: typeof ThumbsUp;
}> = [
  { value: "useful", label: "Useful", icon: ThumbsUp },
  { value: "somewhat_useful", label: "Somewhat useful", icon: HelpCircle },
  { value: "not_useful", label: "Not useful", icon: ThumbsDown },
];

export function PostFeedback({
  postId,
  initialValue,
  initialSummary,
  initialPinned,
  canRespond,
}: {
  postId: string;
  initialValue: FeedbackValue | null;
  initialSummary: FeedbackSummary;
  initialPinned: boolean;
  canRespond: boolean;
}) {
  const router = useRouter();
  const [value, setValue] = useState(initialValue);
  const [summary, setSummary] = useState(initialSummary);
  const [pinned, setPinned] = useState(initialPinned);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Re-sync when the server sends new values (e.g. after PostActionBar
  // changes the rating and calls router.refresh()).
  const [prevProps, setPrevProps] = useState({ initialValue, initialSummary, initialPinned });
  if (
    initialValue !== prevProps.initialValue ||
    initialSummary !== prevProps.initialSummary ||
    initialPinned !== prevProps.initialPinned
  ) {
    setPrevProps({ initialValue, initialSummary, initialPinned });
    setValue(initialValue);
    setSummary(initialSummary);
    setPinned(initialPinned);
  }

  async function rate(next: FeedbackValue) {
    if (busy) return;
    setBusy(true);
    setError(null);

    const clearing = value === next;
    const previous = value;
    setValue(clearing ? null : next);

    try {
      const response = await fetch(`/api/posts/${postId}/feedback`, {
        method: clearing ? "DELETE" : "POST",
        headers: { "Content-Type": "application/json" },
        body: clearing ? undefined : JSON.stringify({ value: next }),
      });
      const payload = (await response.json()) as {
        error?: string;
        summary?: {
          useful_count: number;
          somewhat_useful_count: number;
          not_useful_count: number;
          total_count: number;
        } | null;
      };
      if (!response.ok) throw new Error(payload.error ?? "Your feedback could not be saved.");

      if (payload.summary) {
        setSummary({
          usefulCount: Number(payload.summary.useful_count ?? 0),
          somewhatUsefulCount: Number(payload.summary.somewhat_useful_count ?? 0),
          notUsefulCount: Number(payload.summary.not_useful_count ?? 0),
          totalCount: Number(payload.summary.total_count ?? 0),
        });
      }
      router.refresh();
    } catch (caught) {
      setValue(previous);
      setError(caught instanceof Error ? caught.message : "Your feedback could not be saved.");
    } finally {
      setBusy(false);
    }
  }

  async function togglePin() {
    if (busy) return;
    setBusy(true);
    setError(null);

    try {
      const response = await fetch("/api/pins", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ post_id: postId, pinned: !pinned }),
      });
      const payload = (await response.json()) as { is_pinned?: boolean; error?: string };
      if (!response.ok) {
        throw new Error(payload.error ?? "The pin could not be updated.");
      }

      setPinned(Boolean(payload.is_pinned));
      router.refresh();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "The pin could not be updated.");
    } finally {
      setBusy(false);
    }
  }

  const counts: Record<FeedbackValue, number> = {
    useful: summary.usefulCount,
    somewhat_useful: summary.somewhatUsefulCount,
    not_useful: summary.notUsefulCount,
  };

  return (
    <section className="post-feedback" id="feedback" aria-label="Was this useful?">
      <div className="post-feedback-head">
        <strong>Was this useful to you?</strong>
        <span>Feedback records fit, not popularity — nothing is ranked by it.</span>
      </div>

      <div className="post-feedback-options">
        {OPTIONS.map((option) => {
          const Icon = option.icon;
          const isActive = value === option.value;
          return (
            <button
              key={option.value}
              type="button"
              className={cn("feedback-chip", isActive && "feedback-chip-active")}
              onClick={() => void rate(option.value)}
              disabled={busy || !canRespond}
              aria-pressed={isActive}
            >
              <Icon size={14} className={isActive ? "fill-current" : undefined} aria-hidden="true" />
              <span>{option.label}</span>
              <span className="feedback-chip-count">{counts[option.value]}</span>
            </button>
          );
        })}

        <button
          type="button"
          className={cn("feedback-chip", pinned && "feedback-chip-active")}
          onClick={() => void togglePin()}
          disabled={busy || !canRespond}
          aria-pressed={pinned}
        >
          {pinned ? <BookmarkCheck size={14} aria-hidden="true" /> : <Bookmark size={14} aria-hidden="true" />}
          <span>{pinned ? "Pinned" : "Pin"}</span>
        </button>
      </div>

      {!canRespond ? (
        <p className="comment-signin">Rating and pinning are available to verified organizations and reviewers.</p>
      ) : null}
      {error ? <p className="form-error" role="alert">{error}</p> : null}
    </section>
  );
}

