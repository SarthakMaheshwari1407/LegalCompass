"use client";

import { BadgeCheck, Check, X } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { Button } from "@/components/ui/Button";

export type VerificationRequestRow = {
  id: string;
  profileId: string;
  requestType: "organization" | "peer_reviewer";
  displayName: string;
  payload: Record<string, unknown>;
  createdAt: string;
};

export function VerificationQueue({ initialRows }: { initialRows: VerificationRequestRow[] }) {
  const router = useRouter();
  const [rows, setRows] = useState(initialRows);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function decide(row: VerificationRequestRow, approve: boolean) {
    setBusyId(row.id);
    setError(null);

    try {
      const response = await fetch("/api/admin/verifications", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          id: row.id,
          approve,
          profileId: row.profileId,
          requestType: row.requestType,
          orgName: (row.payload.org_name as string) || row.displayName,
          description: row.payload.description as string,
        }),
      });

      const payload = (await response.json()) as { ok?: boolean; error?: string };
      if (!response.ok || !payload.ok) {
        throw new Error(payload.error ?? "The decision could not be saved.");
      }

      setRows((current) => current.filter((item) => item.id !== row.id));
      router.refresh();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "The decision could not be saved.");
    } finally {
      setBusyId(null);
    }
  }

  if (!rows.length) {
    return (
      <div className="quiet-state">
        <BadgeCheck size={28} aria-hidden="true" />
        <h2>No applications waiting</h2>
        <p>Organization partnership and peer reviewer applications appear here.</p>
      </div>
    );
  }

  return (
    <div className="verification-list">
      {error ? <p className="form-error" role="alert">{error}</p> : null}

      {rows.map((row) => (
        <article className="verification-row" key={row.id}>
          <div className="verification-row-meta">
            <span className="status-label status-pending">
              {row.requestType === "organization" ? "Organization" : "Peer reviewer"}
            </span>
            <time>{new Date(row.createdAt).toLocaleDateString("en-IN")}</time>
          </div>

          <h2>{(row.payload.org_name as string | undefined) ?? row.displayName}</h2>

          {Object.entries(row.payload)
            .filter(([key]) => key !== "org_name")
            .map(([key, value]) => (
              <p key={key} className="verification-field">
                <strong>{key.replace(/_/g, " ")}</strong>
                <span>{typeof value === "string" ? value : JSON.stringify(value)}</span>
              </p>
            ))}

          <div className="verification-actions">
            <Button type="button" onClick={() => void decide(row, true)} disabled={busyId === row.id}>
              <Check size={15} aria-hidden="true" /> Verify
            </Button>
            <Button
              type="button"
              variant="ghost"
              onClick={() => void decide(row, false)}
              disabled={busyId === row.id}
            >
              <X size={15} aria-hidden="true" /> Reject
            </Button>
          </div>
        </article>
      ))}
    </div>
  );
}
