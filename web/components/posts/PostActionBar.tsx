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
import { useRouter } from "next/navigation";
import { useState } from "react";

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
  cached?: boolean;
  translation?: KannadaTranslation;
  error?: string;
};

type FeedbackResponse = {
  error?: string;
  summary?: { useful_count: number } | null;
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
  initialSaved,
  initialUseful,
  compact = false,
}: {
  postId: string;
  usefulCount: number;
  commentCount: number;
  initialSaved: boolean;
  initialUseful: boolean;
  compact?: boolean;
}) {
  const router = useRouter();
  const [saved, setSaved] = useState(initialSaved);
  const [isUseful, setIsUseful] = useState(initialUseful);
  const [localUsefulCount, setLocalUsefulCount] = useState<number>(usefulCount);
  const [busy, setBusy] = useState(false);
  const [translation, setTranslation] = useState<KannadaTranslation | null>(null);
  const [translationOpen, setTranslationOpen] = useState(false);
  const [translating, setTranslating] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);

  // Re-sync when the server sends new values (e.g. after router.refresh()).
  const [prevProps, setPrevProps] = useState({ usefulCount, initialSaved, initialUseful });
  if (
    usefulCount !== prevProps.usefulCount ||
    initialSaved !== prevProps.initialSaved ||
    initialUseful !== prevProps.initialUseful
  ) {
    setPrevProps({ usefulCount, initialSaved, initialUseful });
    setLocalUsefulCount(usefulCount);
    setSaved(initialSaved);
    setIsUseful(initialUseful);
  }

  async function toggleUseful() {
    if (busy) return;
    const next = !isUseful;
    setBusy(true);
    try {
      const response = await fetch(`/api/posts/${postId}/feedback`, {
        method: next ? "POST" : "DELETE",
        headers: { "Content-Type": "application/json" },
        body: next ? JSON.stringify({ value: "useful" }) : undefined,
      });
      const payload = (await response.json()) as FeedbackResponse;
      if (!response.ok) throw new Error(payload.error ?? "Your feedback could not be saved.");

      setIsUseful(next);
      setLocalUsefulCount(Number(payload.summary?.useful_count ?? 0));
      setNotice(next ? "Marked as useful." : "Removed useful feedback.");
      router.refresh();
    } catch (caught) {
      setNotice(caught instanceof Error ? caught.message : "Your feedback could not be saved.");
    } finally {
      setBusy(false);
    }
  }

  async function toggleSave() {
    if (busy) return;
    const next = !saved;
    setBusy(true);
    try {
      const response = await fetch("/api/pins", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ post_id: postId, pinned: next }),
      });
      const payload = (await response.json()) as { is_pinned?: boolean; error?: string };
      if (!response.ok) throw new Error(payload.error ?? "The post could not be saved.");

      setSaved(Boolean(payload.is_pinned));
      setNotice(payload.is_pinned ? "Saved to your library." : "Removed from saved posts.");
      router.refresh();
    } catch (caught) {
      setNotice(caught instanceof Error ? caught.message : "The post could not be saved.");
    } finally {
      setBusy(false);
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
      const payload = (await response.json()) as TranslationResponse;
      if (!response.ok || !payload.translation) {
        throw new Error(payload.error ?? "Kannada translation could not be retrieved.");
      }

      setTranslation(payload.translation);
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
          disabled={busy}
          className={`post-action-useful ${isUseful ? "action-active useful-active" : ""}`}
          aria-pressed={isUseful}
          title={isUseful ? "Useful (click to undo)" : "Mark this insight as useful"}
        >
          <ThumbsUp size={15} className={isUseful ? "fill-current" : undefined} />
          <span>{localUsefulCount} Useful</span>
        </button>
        <Link href={`/posts/${postId}#discussion`}><MessageSquare size={15} /> {commentCount} Discussion</Link>
        <Link href={`/compare?post=${postId}`}><Columns3 size={15} /> Compare</Link>
        <button type="button" onClick={() => void toggleSave()} disabled={busy} className={saved ? "action-active" : undefined}>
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
