import { NextResponse } from "next/server";
import { z } from "zod";

import { parseJson } from "@/lib/api/parse";
import { databaseError, forbidden, getViewer } from "@/lib/auth/session";
import { createClient } from "@/lib/supabase/server";

const schema = z.object({
  id: z.string().uuid("A valid request id is required."),
  approve: z.boolean(),
});

/**
 * Approve or reject a pending verification request.
 *
 * Who is being verified, and as what, is read from the stored request row —
 * never from the request body — so an admin's click can only ever affect the
 * applicant who actually filed that request.
 */
export async function POST(request: Request) {
  const viewer = await getViewer();
  if (!viewer?.isAdmin) {
    return forbidden("Admin privilege is required to verify organizations.");
  }

  const parsed = await parseJson(request, schema);
  if (!parsed.ok) return parsed.response;
  const { id, approve } = parsed.data;

  const supabase = await createClient();
  const { data: verification, error: readError } = await supabase
    .from("verification_requests")
    .select("id, profile_id, request_type, payload, status")
    .eq("id", id)
    .maybeSingle();
  if (readError) return databaseError("admin verifications read", readError);
  if (!verification) {
    return NextResponse.json({ error: "That request does not exist." }, { status: 404 });
  }
  if (verification.status !== "pending") {
    return NextResponse.json({ error: "That request has already been decided." }, { status: 409 });
  }

  const now = new Date().toISOString();
  const { error: decideError } = await supabase
    .from("verification_requests")
    .update({ status: approve ? "verified" : "rejected", reviewed_by: viewer.userId, reviewed_at: now })
    .eq("id", id);
  if (decideError) return databaseError("admin verifications decide", decideError);

  if (approve && verification.request_type === "organization") {
    const payload = (verification.payload ?? {}) as { org_name?: string; description?: string };
    const { error: orgError } = await supabase.from("organizations").upsert({
      id: verification.profile_id,
      org_name: payload.org_name?.trim() || "Verified organization",
      description: payload.description ?? null,
      verified: true,
      verified_at: now,
    });
    if (orgError) return databaseError("admin verifications organization", orgError);

    const { error: roleError } = await supabase
      .from("profiles")
      .update({ role: "org" })
      .eq("id", verification.profile_id);
    if (roleError) return databaseError("admin verifications role", roleError);
  }

  if (approve && verification.request_type === "peer_reviewer") {
    const { error: reviewerError } = await supabase
      .from("profiles")
      .update({ role: "reviewer", reviewer_status: "verified" })
      .eq("id", verification.profile_id);
    if (reviewerError) return databaseError("admin verifications reviewer", reviewerError);
  }

  return NextResponse.json({ ok: true, approved: approve });
}
