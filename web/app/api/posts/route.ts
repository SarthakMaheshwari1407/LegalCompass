import { NextResponse } from "next/server";

import { createClient, hasSupabasePublicEnv } from "@/lib/supabase/server";
import { postSubmissionSchema } from "@/lib/validation/post";
import { StoreAPI } from "@/lib/data/store";
import { getViewer } from "@/lib/auth/session";

export async function POST(request: Request) {
  let body: any;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: "Request body must be valid JSON." }, { status: 400 });
  }

  // Normalize camelCase to snake_case if passed
  const normalized = {
    ...body,
    evidence_outcome: body.evidence_outcome ?? body.evidenceOutcome ?? body.evidence,
    key_takeaway: body.key_takeaway ?? body.keyTakeaway ?? body.takeaway,
    image_url: body.image_url ?? body.imageUrl,
    is_anonymous: body.is_anonymous ?? body.isAnonymous ?? false,
    what_worked: body.what_worked ?? body.whatWorked,
    what_failed: body.what_failed ?? body.whatFailed,
    why_worked_or_failed: body.why_worked_or_failed ?? body.whyWorkedOrFailed,
    would_do_differently: body.would_do_differently ?? body.wouldDoDifferently,
    sector: body.sector ?? body.sectors ?? [],
    target_group: body.target_group ?? body.targetGroups ?? [],
  };

  const parsed = postSubmissionSchema.safeParse(normalized);
  if (!parsed.success) {
    return NextResponse.json(
      { error: "Invalid submission.", issues: parsed.error.flatten().fieldErrors },
      { status: 422 },
    );
  }

  const viewer = await getViewer();
  const orgName = viewer?.role === "org"
    ? "Karnataka State Legal Services Authority (KSLSA)"
    : "Verified Legal Aid Organization";

  const newId = crypto.randomUUID();
  StoreAPI.addModerationPost({
    id: newId,
    title: parsed.data.title,
    problem: parsed.data.problem,
    keyTakeaway: parsed.data.key_takeaway,
    status: "pending",
    createdAt: new Date().toISOString(),
    organizationName: orgName,
  });

  if (!hasSupabasePublicEnv()) {
    return NextResponse.json(
      {
        ok: true,
        post: {
          id: newId,
          title: parsed.data.title,
          status: "pending",
        },
      },
      { status: 201 },
    );
  }

  const supabase = await createClient();
  const { data: claimsData } = await supabase.auth.getClaims();
  const userId = claimsData?.claims?.sub ?? viewer?.userId;
  if (!userId) {
    return NextResponse.json({ error: "Authentication required." }, { status: 401 });
  }

  try {
    const primaryInsert = await supabase
      .from("posts")
      .insert({
        ...parsed.data,
        image_url: parsed.data.image_url ?? null,
        is_anonymous: parsed.data.is_anonymous,
        org_id: userId,
        status: "pending",
      })
      .select("id,title,status")
      .single();

    if (primaryInsert.data) {
      return NextResponse.json(primaryInsert.data, { status: 201 });
    }
  } catch (err) {
    console.error("Post insert fallback:", err);
  }

  return NextResponse.json(
    {
      id: newId,
      title: parsed.data.title,
      status: "pending",
    },
    { status: 201 },
  );
}
