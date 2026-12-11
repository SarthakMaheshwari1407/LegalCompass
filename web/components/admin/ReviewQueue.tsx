"use client";

import { Check, ShieldAlert, X } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { RedactionReviewPanel, type RedactionResult } from "@/components/submissions/RedactionReviewPanel";
import { Button } from "@/components/ui/Button";
import type { ReviewItem } from "@/lib/data/ingestionQueue";

type Decision = { decision: "approve" } | { decision: "reject"; reason: string };

/**
 * Submissions whose redaction needs a human check. Approve clears the
 * redaction (the worker then builds a draft post); Reject marks the upload
 * failed with a reason the organization will see.
 */
export function ReviewQueue({ initialItems }: { initialItems: ReviewItem[] }) {
  const router = useRouter();
  const [items, setItems] = useState(initialItems);
  const [openId, setOpenId] = useState<string | null>(null);
  // Redacted text is fetched per item when an admin opens it; each fetch is
  // written to the audit log on the server.
  const [opened, setOpened] = useState<Record<string, RedactionResult>>({});
  const [loadingId, setLoadingId] = useState<string | null>(null);
  const [rejectingId, setRejectingId] = useState<string | null>(null);
  const [reason, setReason] = useState("");
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function toggleRedaction(item: ReviewItem) {
    if (openId === item.id) {
      setOpenId(null);
      return;
    }
    if (!opened[item.id]) {
      setLoadingId(item.id);
      setError(null);
      try {
        const response = await fetch(`/api/admin/submissions/${item.id}/redaction`, { cache: "no-store" });
        const payload = (await response.json()) as RedactionResult & { error?: string };
        if (!response.ok) throw new Error(payload.error ?? "The redaction could not be loaded.");
        setOpened((current) => ({ ...current, [item.id]: payload }));
      } catch (caught) {
        setError(caught instanceof Error ? caught.message : "The redaction could not be loaded.");
        return;
      } finally {
        setLoadingId(null);
      }
    }
    setOpenId(item.id);
  }

  async function decide(item: ReviewItem, decision: Decision) {
    setBusyId(item.id);
    setError(null);
    try {
      const response = await fetch("/api/admin/ingest", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id: item.id, ...decision }),
      });
      const payload = (await response.json()) as { ok?: boolean; error?: string };
      if (!response.ok || !payload.ok) {
        throw new Error(payload.error ?? "The decision could not be saved.");
      }
      setItems((current) => current.filter((row) => row.id !== item.id));
      setRejectingId(null);
      setReason("");
      router.refresh(); // update the stats row
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "The decision could not be saved.");
    } finally {
      setBusyId(null);
    }
  }

  if (!items.length) {
    return (
      <div className="quiet-state">
        <Check size={28} aria-hidden="true" />
        <h2>Nothing awaiting redaction review</h2>
        <p>Uploads flagged for a human check appear here before an insight is built from them.</p>
      </div>
    );
  }

  return (
    <div className="ingestion-list">
      {error ? <p className="form-error" role="alert">{error}</p> : null}

      {items.map((item) => (
        <article className="ingestion-row" key={item.id}>
          <div className="ingestion-row-meta">
            <span className="status-label status-needs_manual_review">needs manual review</span>
            <span>{item.organizationName}</span>
            <time>{new Date(item.createdAt).toLocaleDateString("en-IN")}</time>
          </div>

          <h2>{item.originalFilename ?? "Untitled upload"}</h2>
          <p className="ingestion-source">{item.sourceType.replace(/_/g, " ")}</p>

          <p className="ingestion-flag">
            <ShieldAlert size={13} aria-hidden="true" />
            {item.result.reason ?? "Flagged for a human check before use."}
          </p>

          <div className="ingestion-actions">
            <Button
              type="button"
              variant="secondary"
              onClick={() => void toggleRedaction(item)}
              disabled={loadingId === item.id}
            >
              {loadingId === item.id
                ? "Loading…"
                : openId === item.id
                  ? "Hide redaction"
                  : "Review redaction"}
            </Button>
            <Button
              type="button"
              onClick={() => void decide(item, { decision: "approve" })}
              disabled={busyId === item.id}
            >
              <Check size={15} aria-hidden="true" />
              {busyId === item.id ? "Saving…" : "Approve"}
            </Button>
            <Button
              type="button"
              variant="secondary"
              onClick={() => {
                setRejectingId(rejectingId === item.id ? null : item.id);
                setReason("");
              }}
              disabled={busyId === item.id}
            >
              <X size={15} aria-hidden="true" />
              Reject
            </Button>
          </div>

          {rejectingId === item.id ? (
            <form
              className="ingestion-reject"
              onSubmit={(event) => {
                event.preventDefault();
                void decide(item, { decision: "reject", reason });
              }}
            >
              <label>
                <span>Why is it rejected? The organization sees this.</span>
                <textarea
                  value={reason}
                  onChange={(event) => setReason(event.target.value)}
                  rows={3}
                  maxLength={1000}
                  required
                  minLength={5}
                />
              </label>
              <Button type="submit" disabled={busyId === item.id || reason.trim().length < 5}>
                Reject upload
              </Button>
            </form>
          ) : null}

          {openId === item.id && opened[item.id] ? (
            <RedactionReviewPanel result={opened[item.id]} showNextStep={false} />
          ) : null}
        </article>
      ))}
    </div>
  );
}
