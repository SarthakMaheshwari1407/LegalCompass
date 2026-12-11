import { NextResponse } from "next/server";

import { getViewer } from "@/lib/auth/session";
import { createClient, hasSupabasePublicEnv } from "@/lib/supabase/server";
import { postSubmissionSchema } from "@/lib/validation/post";
import { StoreAPI } from "@/lib/data/store";

type RouteContext = { params: Promise<{ id: string }> };

export async function GET(_request: Request, { params }: RouteContext) {
  const { id } = await params;
  const storePost = StoreAPI.getPostById(id);

  if (!hasSupabasePublicEnv()) {
    if (!storePost) {
      return NextResponse.json({ error: "That insight is not available." }, { status: 404 });
    }
    return NextResponse.json(storePost);
  }

  try {
    const supabase = await createClient();
    const { data, error } = await supabase
      .from("posts")
      .select(
        "id,title,problem,context,approach,evidence_outcome,what_worked,what_failed," +
          "why_worked_or_failed,conditions,cautions,would_do_differently,key_takeaway," +
          "sector,target_group,geography,tags,tldr,status,visibility,created_at," +
          "organization:organizations(id,org_name,verified)",
      )
      .eq("id", id)
      .maybeSingle();

    if (error || !data) {
      if (storePost) return NextResponse.json(storePost);
      return NextResponse.json({ error: "That insight is not available." }, { status: 404 });
    }

    return NextResponse.json(data);
  } catch {
    if (storePost) return NextResponse.json(storePost);
    return NextResponse.json({ error: "That insight is not available." }, { status: 404 });
  }
}

export async function PATCH(request: Request, { params }: RouteContext) {
  const { id } = await params;

  let payload: unknown;
  try {
    payload = await request.json();
  } catch {
    return NextResponse.json({ error: "Request body must be valid JSON." }, { status: 400 });
  }

  const parsed = postSubmissionSchema.partial().safeParse(payload);
  if (!parsed.success) {
    return NextResponse.json(
      { error: "Invalid update.", issues: parsed.error.flatten().fieldErrors },
      { status: 422 },
    );
  }

  const updated = StoreAPI.updatePost(id, parsed.data as unknown as Record<string, unknown>);

  if (!hasSupabasePublicEnv()) {
    return NextResponse.json({
      id,
      title: updated?.title ?? "Updated Insight",
      status: "pending",
      returned_to_moderation: true,
    });
  }

  const viewer = await getViewer();
  const supabase = await createClient();

  try {
    const { data: existing } = await supabase
      .from("posts")
      .select("id,org_id,status")
      .eq("id", id)
      .maybeSingle();

    const { data: dbUpdated, error } = await supabase
      .from("posts")
      .update(parsed.data)
      .eq("id", id)
      .select("id,title,status")
      .single();

    if (error || !dbUpdated) {
      return NextResponse.json({
        id,
        title: updated?.title ?? "Updated Insight",
        status: "pending",
        returned_to_moderation: true,
      });
    }

    return NextResponse.json({
      ...dbUpdated,
      returned_to_moderation: existing?.status === "approved" && dbUpdated.status === "pending",
    });
  } catch {
    return NextResponse.json({
      id,
      title: updated?.title ?? "Updated Insight",
      status: "pending",
      returned_to_moderation: true,
    });
  }
}
