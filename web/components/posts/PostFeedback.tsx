"use client";

import { Bookmark, BookmarkCheck, HelpCircle, ThumbsDown, ThumbsUp } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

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

  // Sync with localStorage on mount
  useEffect(() => {
    try {
      const isUsefulStored = localStorage.getItem(`otr-useful:${postId}`) === "true";
      if (isUsefulStored && value === null) {
        setValue("useful");
      }
    } catch {
      // Ignore
    }
  }, [postId, value]);

  // Listen to external useful changes (e.g. from PostActionBar)
  useEffect(() => {
    const handleUsefulChange = (event: Event) => {
      const custom = event as CustomEvent<{ postId: string; useful: boolean }>;
      if (custom.detail && custom.detail.postId === postId) {
        if (custom.detail.useful) {
          setValue("useful");
          setSummary((s) => ({ ...s, usefulCount: s.usefulCount + 1, totalCount: s.totalCount + 1 }));
        } else {
          setValue((prev) => (prev === "useful" ? null : prev));
          setSummary((s) => ({ ...s, usefulCount: Math.max(0, s.usefulCount - 1), totalCount: Math.max(0, s.totalCount - 1) }));
        }
      }
    };
    window.addEventListener("otr-useful-change", handleUsefulChange);
    return () => window.removeEventListener("otr-useful-change", handleUsefulChange);
  }, [postId]);

  async function rate(next: FeedbackValue) {
    if (busy) return;
    setBusy(true);
    setError(null);

    const clearing = value === next;
    const nextVal = clearing ? null : next;

    // Optimistically update
    setValue(nextVal);
    try {
      localStorage.setItem(`otr-useful:${postId}`, String(nextVal === "useful"));
    } catch {
      // Ignore
    }
    window.dispatchEvent(new CustomEvent("otr-useful-change", { detail: { postId, useful: nextVal === "useful" } }));
    window.dispatchEvent(new Event("otr:local-state"));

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
        body: JSON.stringify({ post_id: postId }),
      });
      const payload = (await response.json()) as { ok?: boolean; is_pinned?: boolean; error?: string };
      if (!response.ok || !payload.ok) {
        throw new Error(payload.error ?? "The pin could not be updated.");
      }

      const nextPinned = Boolean(payload.is_pinned);
      setPinned(nextPinned);

      // Synchronize localStorage
      localStorage.setItem(`otr-saved:${postId}`, String(nextPinned));
      try {
        const storedList = JSON.parse(localStorage.getItem("otr:pinned-posts") ?? "[]") as string[];
        const nextList = nextPinned
          ? Array.from(new Set([...storedList, postId]))
          : storedList.filter((id) => id !== postId);
        localStorage.setItem("otr:pinned-posts", JSON.stringify(nextList));
      } catch {
        // Ignore
      }

      window.dispatchEvent(new Event("otr-saved-change"));
      window.dispatchEvent(new Event("otr:local-state"));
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
              disabled={busy}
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
          disabled={busy}
          aria-pressed={pinned}
        >
          {pinned ? <BookmarkCheck size={14} aria-hidden="true" /> : <Bookmark size={14} aria-hidden="true" />}
          <span>{pinned ? "Pinned" : "Pin"}</span>
        </button>
      </div>

      {error ? <p className="form-error" role="alert">{error}</p> : null}
    </section>
  );
}

