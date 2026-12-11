import { NextResponse } from "next/server";

import { databaseError, getViewer, unauthorized } from "@/lib/auth/session";
import { createClient } from "@/lib/supabase/server";
import { postSubmissionSchema } from "@/lib/validation/post";

type RouteContext = { params: Promise<{ id: string }> };

const NOT_AVAILABLE = { error: "That insight is not available." };

/** One post. RLS decides visibility; hidden and missing posts both return 404. */
export async function GET(_request: Request, { params }: RouteContext) {
  const { id } = await params;
  const supabase = await createClient();
  const { data, error } = await supabase
    .from("posts")
    .select(
      "id,title,problem,context,approach,evidence_outcome,what_worked,what_failed,why_worked_or_failed,conditions,cautions,would_do_differently,key_takeaway,sector,target_group,geography,tags,tldr,status,visibility,is_anonymous,created_at,org_id,organization:organizations(id,org_name,verified)",
    )
    .eq("id", id)
    .maybeSingle();

  if (error) return databaseError("posts/[id] GET", error);
  if (!data) return NextResponse.json(NOT_AVAILABLE, { status: 404 });

  // Only the owning organization and admins learn who published an
  // anonymous post.
  const { org_id: orgId, ...post } = data;
  if (post.is_anonymous) {
    const viewer = await getViewer();
    if (viewer?.userId !== orgId && !viewer?.isAdmin) {
      return NextResponse.json({ ...post, organization: null });
    }
  }
  return NextResponse.json(post);
}

/**
 * Edit a post. RLS only lets the owning organization (or an admin) update it,
 * and the reset_status trigger sends an approved post back to moderation when
 * its content changes.
 */
export async function PATCH(request: Request, { params }: RouteContext) {
  const { id } = await params;
  const viewer = await getViewer();
  if (!viewer) return unauthorized();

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

  const supabase = await createClient();
  const { data: existing, error: readError } = await supabase
    .from("posts")
    .select("id,status")
    .eq("id", id)
    .maybeSingle();
  if (readError) return databaseError("posts/[id] PATCH read", readError);
  if (!existing) return NextResponse.json(NOT_AVAILABLE, { status: 404 });

  const { data: updated, error } = await supabase
    .from("posts")
    .update(parsed.data)
    .eq("id", id)
    .select("id,title,status");
  if (error) return databaseError("posts/[id] PATCH", error);
  // RLS hides rows the caller may not update, so 0 rows = not allowed.
  if (!updated || updated.length === 0) {
    return NextResponse.json({ error: "You can only edit your own insights." }, { status: 403 });
  }

  return NextResponse.json({
    ...updated[0],
    returned_to_moderation: existing.status === "approved" && updated[0].status === "pending",
  });
}
