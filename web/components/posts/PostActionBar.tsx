"use client";

import {
  Bookmark,
  BookmarkCheck,
  Columns3,
  Languages,
  Link2,
  MessageSquare,
  ThumbsUp,
} from "lucide-react";
import Link from "next/link";
import { useCallback, useState, useSyncExternalStore } from "react";

type KannadaTranslation = {
  title: string;
  problem: string;
  context: string;
  approach: string;
  evidence_outcome: string;
  key_takeaway: string;
  what_worked: string | null;
  what_failed: string | null;
  why_worked_or_failed: string | null;
  conditions: string | null;
  cautions: string | null;
  would_do_differently: string | null;
  tldr: string | null;
};

type TranslationResponse = {
  cached: boolean;
  translation: KannadaTranslation;
  error?: string;
};

const FULL_FIELDS: Array<[keyof KannadaTranslation, string]> = [
  ["context", "ಕ್ಷೇತ್ರದ ಸಂದರ್ಭ"],
  ["approach", "ನಾವು ಮಾಡಿದದ್ದು"],
  ["evidence_outcome", "ಬದಲಾವಣೆ ಮತ್ತು ಸಾಕ್ಷ್ಯ"],
  ["key_takeaway", "ಮುಖ್ಯ ಕಲಿಕೆ"],
  ["what_worked", "ಏನು ಫಲ ನೀಡಿತು"],
  ["what_failed", "ಏನು ಫಲಿಸಲಿಲ್ಲ"],
  ["cautions", "ಎಚ್ಚರಿಕೆ"],
  ["conditions", "ಮರುಬಳಕೆಯ ಷರತ್ತುಗಳು"],
  ["would_do_differently", "ಮುಂದಿನ ಬಾರಿ"],
];

export function PostActionBar({
  postId,
  usefulCount,
  commentCount,
  compact = false,
}: {
  postId: string;
  usefulCount: number;
  commentCount: number;
  compact?: boolean;
}) {
  const subscribeToLocal = useCallback((onChange: () => void) => {
    window.addEventListener("storage", onChange);
    window.addEventListener("otr-saved-change", onChange);
    window.addEventListener("otr-useful-change", onChange);
    window.addEventListener("otr:local-state", onChange);
    return () => {
      window.removeEventListener("storage", onChange);
      window.removeEventListener("otr-saved-change", onChange);
      window.removeEventListener("otr-useful-change", onChange);
      window.removeEventListener("otr:local-state", onChange);
    };
  }, []);

  const getSavedSnapshot = useCallback(() => {
    try {
      const isSaved = localStorage.getItem(`otr-saved:${postId}`) === "true";
      if (isSaved) return true;
      const pinnedList = JSON.parse(localStorage.getItem("otr:pinned-posts") ?? "[]") as string[];
      return pinnedList.includes(postId);
    } catch {
      return false;
    }
  }, [postId]);

  const getUsefulSnapshot = useCallback(() => {
    try {
      return localStorage.getItem(`otr-useful:${postId}`) === "true";
    } catch {
      return false;
    }
  }, [postId]);

  const saved = useSyncExternalStore(subscribeToLocal, getSavedSnapshot, () => false);
  const isUseful = useSyncExternalStore(subscribeToLocal, getUsefulSnapshot, () => false);

  const [localUsefulCount, setLocalUsefulCount] = useState<number>(usefulCount);
  const [translation, setTranslation] = useState<KannadaTranslation | null>(null);
  const [translationOpen, setTranslationOpen] = useState(false);
  const [translating, setTranslating] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);

  // Sync usefulCount if prop changes
  const [prevUsefulProp, setPrevUsefulProp] = useState(usefulCount);
  if (usefulCount !== prevUsefulProp) {
    setPrevUsefulProp(usefulCount);
    setLocalUsefulCount(usefulCount);
  }

  async function toggleUseful() {
    const next = !isUseful;
    setLocalUsefulCount((c) => Math.max(0, c + (next ? 1 : -1)));
    try {
      localStorage.setItem(`otr-useful:${postId}`, String(next));
    } catch {
      // Ignore
    }

    window.dispatchEvent(new CustomEvent("otr-useful-change", { detail: { postId, useful: next } }));
    window.dispatchEvent(new Event("otr:local-state"));
    setNotice(next ? "Marked as useful." : "Removed useful feedback.");

    try {
      await fetch(`/api/posts/${postId}/feedback`, {
        method: next ? "POST" : "DELETE",
        headers: { "Content-Type": "application/json" },
        body: next ? JSON.stringify({ value: "useful" }) : undefined,
      });
    } catch {
      // Offline fallback
    }
  }

  async function toggleSave() {
    const next = !saved;
    localStorage.setItem(`otr-saved:${postId}`, String(next));
    try {
      const storedList = JSON.parse(localStorage.getItem("otr:pinned-posts") ?? "[]") as string[];
      const nextList = next
        ? Array.from(new Set([...storedList, postId]))
        : storedList.filter((id) => id !== postId);
      localStorage.setItem("otr:pinned-posts", JSON.stringify(nextList));
    } catch {
      // Ignore
    }

    window.dispatchEvent(new Event("otr-saved-change"));
    window.dispatchEvent(new Event("otr:local-state"));
    setNotice(next ? "Saved to your library." : "Removed from saved posts.");

    try {
      await fetch("/api/pins", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ post_id: postId }),
      });
    } catch {
      // Offline fallback already handled
    }
  }

  async function share() {
    const url = `${window.location.origin}/posts/${postId}`;
    if (navigator.share) {
      await navigator.share({ title: "LegalCompass insight", url }).catch(() => undefined);
      return;
    }
    await navigator.clipboard.writeText(url);
    setNotice("Link copied to clipboard.");
  }

  async function toggleTranslation() {
    setNotice(null);
    if (translation) {
      setTranslationOpen((current) => !current);
      return;
    }

    setTranslating(true);
    try {
      const response = await fetch("/api/agent/translate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ post_id: postId }),
      });
      const payload = (await response.json()) as (TranslationResponse & Partial<KannadaTranslation>);
      if (!response.ok) throw new Error(payload.error ?? "Translation failed.");
      
      const resolvedTranslation = payload.translation ?? (
        payload.title && payload.problem
          ? {
              title: payload.title,
              problem: payload.problem,
              context: payload.context ?? "",
              approach: payload.approach ?? "",
              evidence_outcome: payload.evidence_outcome ?? "",
              key_takeaway: payload.key_takeaway ?? "",
              what_worked: payload.what_worked ?? null,
              what_failed: payload.what_failed ?? null,
              why_worked_or_failed: payload.why_worked_or_failed ?? null,
              conditions: payload.conditions ?? null,
              cautions: payload.cautions ?? null,
              would_do_differently: payload.would_do_differently ?? null,
              tldr: payload.tldr ?? null,
            }
          : null
      );

      if (!resolvedTranslation) {
        throw new Error("Kannada translation could not be retrieved.");
      }

      setTranslation(resolvedTranslation);
      setTranslationOpen(true);
      setNotice(payload.cached ? "Loaded saved Kannada translation." : "Kannada translation created and saved.");
    } catch (caught) {
      setNotice(caught instanceof Error ? caught.message : "Translation failed.");
    } finally {
      setTranslating(false);
    }
  }

  return (
    <div className="post-action-shell">
      <div className="post-action-bar" aria-label="Post actions">
        <button
          type="button"
          onClick={() => void toggleUseful()}
          className={`post-action-useful ${isUseful ? "action-active useful-active" : ""}`}
          aria-pressed={isUseful}
          title={isUseful ? "Useful (click to undo)" : "Mark this insight as useful"}
        >
          <ThumbsUp size={15} className={isUseful ? "fill-current" : undefined} />
          <span>{localUsefulCount} Useful</span>
        </button>
        <Link href={`/posts/${postId}#discussion`}><MessageSquare size={15} /> {commentCount} Discussion</Link>
        <Link href={`/compare?post=${postId}`}><Columns3 size={15} /> Compare</Link>
        <button type="button" onClick={() => void toggleSave()} className={saved ? "action-active" : undefined}>
          {saved ? <BookmarkCheck size={15} /> : <Bookmark size={15} />} {saved ? "Saved" : "Save"}
        </button>
        <button type="button" onClick={() => void share()}><Link2 size={15} /> Share</button>
        <button
          type="button"
          onClick={() => void toggleTranslation()}
          className={translationOpen ? "translate-active" : "translate-action"}
          disabled={translating}
        >
          <Languages size={15} /> {translating ? "Translating…" : translationOpen ? "English" : "ಕನ್ನಡ / Kannada"}
        </button>
        {compact ? <Link className="read-full-link" href={`/posts/${postId}`}>Read full report →</Link> : null}
      </div>

      {notice ? <p className="post-action-notice" role="status">{notice}</p> : null}

      {translationOpen && translation ? (
        <section className="kannada-translation" lang="kn" aria-label="Kannada translation">
          <div className="kannada-translation-heading">
            <span>ಕನ್ನಡ ಅನುವಾದ</span>
            <small>OTR ದಾಖಲೆಯ ನಿಷ್ಠಾವಂತ ಅನುವಾದ</small>
          </div>
          <h3>{translation.title}</h3>
          <p>{translation.problem}</p>
          {compact ? (
            <div><strong>ಮುಖ್ಯ ಕಲಿಕೆ</strong><p>{translation.key_takeaway}</p></div>
          ) : (
            FULL_FIELDS.map(([field, label]) => translation[field] ? (
              <div key={field}><strong>{label}</strong><p>{translation[field]}</p></div>
            ) : null)
          )}
        </section>
      ) : null}
    </div>
  );
}
