import { NextResponse } from "next/server";
import { z } from "zod";
import { getViewer, unauthorized } from "@/lib/auth/session";
import { createClient, hasSupabasePublicEnv } from "@/lib/supabase/server";
import { StoreAPI } from "@/lib/data/store";

const schema = z.object({
  org_name: z.string().trim().min(2).max(200).optional(),
  orgName: z.string().trim().min(2).max(200).optional(),
  description: z.string().trim().min(3).max(4000).optional(),
  statementOfWork: z.string().trim().min(3).max(4000).optional(),
  proof: z.string().trim().min(2).max(4000).optional(),
  website: z.string().trim().max(500).optional(),
  focalPersonName: z.string().trim().max(200).optional(),
  focalPersonEmail: z.string().trim().max(200).optional(),
  focalPersonRole: z.string().trim().max(200).optional(),
  sectors: z.array(z.string()).optional(),
  primaryJurisdiction: z.string().optional(),
});

export async function POST(request: Request) {
  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: "Invalid JSON body." }, { status: 400 });
  }

  const parsed = schema.safeParse(body);
  if (!parsed.success) {
    return NextResponse.json(
      { error: "Provide organization name and practice details." },
      { status: 422 },
    );
  }

  const orgName = parsed.data.org_name || parsed.data.orgName;
  const description = parsed.data.description || parsed.data.statementOfWork || "Organization verification request";
  const proof = parsed.data.proof || parsed.data.website || "Field operations documentation provided";

  if (!orgName) {
    return NextResponse.json({ error: "Organization name is required." }, { status: 422 });
  }

  const viewer = await getViewer();
  const profileId = viewer?.userId ?? "demo-applicant-" + Date.now();
  const displayName = orgName;

  if (!hasSupabasePublicEnv()) {
    const row = StoreAPI.addVerificationRequest({
      profileId,
      requestType: "organization",
      displayName,
      payload: {
        org_name: orgName,
        description,
        proof,
        website: parsed.data.website,
        focalPersonName: parsed.data.focalPersonName,
        focalPersonEmail: parsed.data.focalPersonEmail,
        focalPersonRole: parsed.data.focalPersonRole,
        sectors: parsed.data.sectors,
        primaryJurisdiction: parsed.data.primaryJurisdiction,
      },
    });
    return NextResponse.json({ ok: true, request: row, application: row }, { status: 201 });
  }

  try {
    const supabase = await createClient();
    const { data, error } = await supabase.from("verification_requests").insert({
      profile_id: profileId,
      request_type: "organization",
      payload: {
        org_name: parsed.data.org_name,
        description: parsed.data.description,
        proof: parsed.data.proof,
      },
    }).select("id").single();

    if (error) {
      StoreAPI.addVerificationRequest({
        profileId,
        requestType: "organization",
        displayName,
        payload: {
          org_name: parsed.data.org_name,
          description: parsed.data.description,
          proof: parsed.data.proof,
        },
      });
    }

    return NextResponse.json({ ok: true, id: data?.id }, { status: 201 });
  } catch {
    const row = StoreAPI.addVerificationRequest({
      profileId,
      requestType: "organization",
      displayName,
      payload: {
        org_name: parsed.data.org_name,
        description: parsed.data.description,
        proof: parsed.data.proof,
      },
    });
    return NextResponse.json({ ok: true, request: row }, { status: 201 });
  }
}

export async function GET() {
  if (!hasSupabasePublicEnv()) {
    return NextResponse.json({ rows: StoreAPI.getVerifications() });
  }

  try {
    const supabase = await createClient();
    const { data, error } = await supabase
      .from("verification_requests")
      .select("id, profile_id, request_type, payload, created_at, profile:profiles(display_name)")
      .eq("status", "pending")
      .order("created_at", { ascending: true });

    if (error || !data || data.length === 0) {
      return NextResponse.json({ rows: StoreAPI.getVerifications() });
    }

    return NextResponse.json({ rows: data });
  } catch {
    return NextResponse.json({ rows: StoreAPI.getVerifications() });
  }
}
