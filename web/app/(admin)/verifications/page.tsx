import type { Metadata } from "next";

import {
  VerificationQueue,
  type VerificationRequestRow,
} from "@/components/admin/VerificationQueue";
import { createClient } from "@/lib/supabase/server";

export const metadata: Metadata = { title: "Verifications" };

export default async function VerificationsPage() {
  const supabase = await createClient();
  const { data, error } = await supabase
    .from("verification_requests")
    .select("id, profile_id, request_type, payload, created_at, profile:profiles!verification_requests_profile_id_fkey(display_name)")
    .eq("status", "pending")
    .order("created_at", { ascending: true });
  if (error) console.error("VerificationsPage:", error);
  const hasError = Boolean(error);

  const rows: VerificationRequestRow[] = (data ?? []).map((row) => {
    const profile = row.profile as { display_name: string } | Array<{ display_name: string }> | null;
    const resolved = Array.isArray(profile) ? profile[0] : profile;
    return {
      id: row.id,
      profileId: row.profile_id,
      requestType: row.request_type as VerificationRequestRow["requestType"],
      displayName: resolved?.display_name ?? "Applicant",
      payload: (row.payload ?? {}) as Record<string, unknown>,
      createdAt: row.created_at,
    };
  });

  return (
    <div className="admin-page">
      <header className="admin-page-header">
        <div>
          <span className="page-eyebrow">OutLawed India operations</span>
          <h1>Verifications</h1>
          <p>
            Manual credentialing. Verifying an organization is what permits it to
            submit at all; verifying a reviewer is what permits structured critique.
          </p>
        </div>
        <strong>{rows.length} waiting</strong>
      </header>

      {hasError ? <p className="form-error">The verification queue could not be loaded.</p> : null}
      <VerificationQueue initialRows={rows} />
    </div>
  );
}
