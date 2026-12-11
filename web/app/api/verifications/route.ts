import { NextResponse } from "next/server";
import { z } from "zod";

import { parseJson } from "@/lib/api/parse";
import { databaseError, getViewer, unauthorized } from "@/lib/auth/session";
import { createClient } from "@/lib/supabase/server";

const schema = z.object({
  org_name: z.string().trim().min(2, "Organization name is required.").max(200),
  description: z.string().trim().min(3, "Describe your organization's practice.").max(4000),
  proof: z.string().trim().min(2, "Add proof of your organization's work.").max(4000),
});

/**
 * Apply to be verified as an organization. The request is always filed for
 * the signed-in account (RLS: profile_id must be auth.uid()); an admin
 * reviews it in the admin portal. Admins read the queue directly from the
 * database there, so there is no list endpoint here.
 */
export async function POST(request: Request) {
  const viewer = await getViewer();
  if (!viewer) return unauthorized();

  const parsed = await parseJson(request, schema);
  if (!parsed.ok) return parsed.response;

  const supabase = await createClient();
  const { data, error } = await supabase
    .from("verification_requests")
    .insert({
      profile_id: viewer.userId,
      request_type: "organization",
      payload: parsed.data,
    })
    .select("id")
    .single();
  if (error) return databaseError("verifications POST", error);

  return NextResponse.json({ ok: true, id: data.id }, { status: 201 });
}
