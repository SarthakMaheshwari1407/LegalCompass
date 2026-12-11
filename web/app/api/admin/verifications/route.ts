import { NextResponse } from "next/server";
import { z } from "zod";
import { forbidden, getViewer, unauthorized } from "@/lib/auth/session";
import { createClient, hasSupabasePublicEnv } from "@/lib/supabase/server";
import { StoreAPI } from "@/lib/data/store";

const schema = z.object({
  id: z.string().min(1),
  approve: z.boolean().optional(),
  action: z.enum(["approve", "reject"]).optional(),
  profileId: z.string().optional(),
  requestType: z.enum(["organization", "peer_reviewer"]).optional(),
  orgName: z.string().optional(),
  description: z.string().optional(),
});

export async function POST(request: Request) {
  const viewer = await getViewer();
  if (!viewer || !viewer.isAdmin) {
    return forbidden("Admin privilege is required to verify organizations.");
  }

  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: "Invalid JSON body." }, { status: 400 });
  }

  const parsed = schema.safeParse(body);
  if (!parsed.success) {
    return NextResponse.json({ error: "Invalid verification decision parameters." }, { status: 422 });
  }

  const { id, approve, action, profileId, requestType, orgName, description } = parsed.data;
  const isApproved = approve !== undefined ? approve : action === "approve";

  // Always update in-memory store
  StoreAPI.decideVerification(id, isApproved);

  if (hasSupabasePublicEnv() && profileId) {
    try {
      const supabase = await createClient();
      await supabase
        .from("verification_requests")
        .update({
          status: approve ? "verified" : "rejected",
          reviewed_by: viewer.userId,
          reviewed_at: new Date().toISOString(),
        })
        .eq("id", id);

      if (approve && requestType === "organization") {
        await supabase.from("organizations").upsert({
          id: profileId,
          org_name: orgName || "Verified Organization",
          description: description ?? null,
          verified: true,
          verified_at: new Date().toISOString(),
        });
        await supabase.from("profiles").update({ role: "org" }).eq("id", profileId);
      }
    } catch (err) {
      console.error("Supabase verification update fallback:", err);
    }
  }

  return NextResponse.json({ ok: true, approved: approve });
}
