"use client";

import { ArrowBigDown, ArrowBigUp, CornerDownRight } from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import { Button } from "@/components/ui/Button";

export type CommentNode = {
  id: string;
  body: string;
  createdAt: string;
  authorName: string;
  authorRole: string | null;
  isAnonymous: boolean;
  isDeleted: boolean;
  upvotes?: number;
  downvotes?: number;
  score?: number;
  replies: CommentNode[];
};

export function CommentItem({
  comment,
  depth,
  onReply,
  busy,
  canReply,
}: {
  comment: CommentNode;
  depth: number;
  onReply: (parentId: string, body: string, isAnonymous: boolean) => Promise<void>;
  busy: boolean;
  canReply: boolean;
}) {
  const [replying, setReplying] = useState(false);
  const [draft, setDraft] = useState("");
  const [anonymous, setAnonymous] = useState(false);

  // Voting state
  const initialVote = (): -1 | 0 | 1 => {
    if (typeof window === "undefined") return 0;
    try {
      const stored = localStorage.getItem(`otr-comment-vote:${comment.id}`);
      if (stored === "1") return 1;
      if (stored === "-1") return -1;
      return 0;
    } catch {
      return 0;
    }
  };

  const [vote, setVote] = useState<-1 | 0 | 1>(initialVote);
  const [score, setScore] = useState<number>(
    comment.score ?? (comment.upvotes ?? 0) - (comment.downvotes ?? 0)
  );

  useEffect(() => {
    setScore(comment.score ?? (comment.upvotes ?? 0) - (comment.downvotes ?? 0));
  }, [comment.score, comment.upvotes, comment.downvotes]);

  useEffect(() => {
    const syncVote = () => {
      try {
        const stored = localStorage.getItem(`otr-comment-vote:${comment.id}`);
        if (stored === "1") setVote(1);
        else if (stored === "-1") setVote(-1);
        else setVote(0);
      } catch {
        // Ignore
      }
    };
    window.addEventListener("storage", syncVote);
    window.addEventListener("otr-comment-vote-change", syncVote);
    return () => {
      window.removeEventListener("storage", syncVote);
      window.removeEventListener("otr-comment-vote-change", syncVote);
    };
  }, [comment.id]);

  async function handleVote(targetVote: 1 | -1) {
    const oldVote = vote;
    const nextVote: -1 | 0 | 1 = oldVote === targetVote ? 0 : targetVote;
    const delta = nextVote - oldVote;

    setVote(nextVote);
    setScore((current) => current + delta);

    try {
      localStorage.setItem(`otr-comment-vote:${comment.id}`, String(nextVote));
      window.dispatchEvent(new Event("otr-comment-vote-change"));

      await fetch("/api/comments", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          action: "vote",
          comment_id: comment.id,
          vote: nextVote,
          prev_vote: oldVote,
        }),
      });
    } catch {
      // Offline fallback
    }
  }

  async function submitReply() {
    if (!draft.trim()) return;
    await onReply(comment.id, draft.trim(), anonymous);
    setDraft("");
    setReplying(false);
  }

  return (
    <li className="comment-item" style={{ marginLeft: depth > 0 ? 20 : 0 }}>
      <div className="comment-body">
        <div className="comment-meta">
          <strong>{comment.authorName}</strong>
          {!comment.isAnonymous && comment.authorRole && comment.authorRole !== "individual" ? (
            <span className="comment-role">{comment.authorRole}</span>
          ) : null}
          <time dateTime={comment.createdAt}>
            {new Date(comment.createdAt).toLocaleDateString("en-IN", {
              day: "numeric",
              month: "short",
            })}
          </time>
        </div>
        <p className={comment.isDeleted ? "comment-deleted" : undefined}>{comment.body}</p>

        {/* Comment actions: Upvote / Downvote & Reply */}
        {!comment.isDeleted ? (
          <div className="comment-actions-bar">
            <div className="comment-vote-group" role="group" aria-label="Comment votes">
              <button
                type="button"
                className={`comment-vote-btn comment-upvote-btn ${vote === 1 ? "comment-vote-active-up" : ""}`}
                onClick={() => void handleVote(1)}
                aria-label="Upvote comment"
                aria-pressed={vote === 1}
                title="Upvote"
              >
                <ArrowBigUp size={16} className={vote === 1 ? "fill-current" : undefined} />
              </button>

              <span className={`comment-score-badge ${vote === 1 ? "score-up" : vote === -1 ? "score-down" : ""}`}>
                {score}
              </span>

              <button
                type="button"
                className={`comment-vote-btn comment-downvote-btn ${vote === -1 ? "comment-vote-active-down" : ""}`}
                onClick={() => void handleVote(-1)}
                aria-label="Downvote comment"
                aria-pressed={vote === -1}
                title="Downvote"
              >
                <ArrowBigDown size={16} className={vote === -1 ? "fill-current" : undefined} />
              </button>
            </div>

            {canReply && depth < 3 ? (
              <button
                type="button"
                className="comment-reply-toggle"
                onClick={() => setReplying((v) => !v)}
              >
                <CornerDownRight size={13} aria-hidden="true" /> Reply
              </button>
            ) : null}
          </div>
        ) : null}

        {replying ? (
          <div className="comment-reply-form">
            <textarea
              className="form-textarea"
              rows={2}
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              placeholder="Add to this thread…"
              autoFocus
            />
            <label className="privacy-choice privacy-choice-compact">
              <input
                type="checkbox"
                checked={anonymous}
                onChange={(event) => setAnonymous(event.target.checked)}
              />
              <span className="privacy-choice-control" aria-hidden="true" />
              <span>
                <strong>Reply anonymously</strong>
                <small>Your identity remains visible only to moderators.</small>
              </span>
            </label>
            <div>
              <Button type="button" variant="secondary" onClick={() => setReplying(false)}>
                Cancel
              </Button>
              <Button type="button" onClick={() => void submitReply()} disabled={busy || !draft.trim()}>
                {busy ? "Posting…" : "Post reply"}
              </Button>
            </div>
          </div>
        ) : null}
      </div>

      {comment.replies.length ? (
        <ul className="comment-children">
          {comment.replies.map((reply) => (
            <CommentItem
              key={reply.id}
              comment={reply}
              depth={depth + 1}
              onReply={onReply}
              busy={busy}
              canReply={canReply}
            />
          ))}
        </ul>
      ) : null}
    </li>
  );
}

