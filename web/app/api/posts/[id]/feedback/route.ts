import { NextResponse } from "next/server";
import { z } from "zod";

import { parseJson } from "@/lib/api/parse";
import { databaseError, getViewer, unauthorized } from "@/lib/auth/session";
import { createClient } from "@/lib/supabase/server";

const schema = z.object({
  value: z.enum(["useful", "somewhat_useful", "not_useful"], {
    message: "Choose a feedback value.",
  }),
});

type RouteContext = { params: Promise<{ id: string }> };

/** The post's feedback counts after a change, from post_feedback_summary. */
async function summaryResponse(postId: string) {
  const supabase = await createClient();
  const { data, error } = await supabase
    .from("post_feedback_summary")
    .select("useful_count, somewhat_useful_count, not_useful_count, total_count")
    .eq("post_id", postId)
    .maybeSingle();
  if (error) return databaseError("feedback summary", error);
  return NextResponse.json({ summary: data });
}

function refused(error: { code?: string }) {
  if (error.code === "42501") {
    return NextResponse.json(
      { error: "Only verified organizations and reviewers can rate posts." },
      { status: 403 },
    );
  }
  return null;
}

/** Rate a post. One rating per (post, user); rating again replaces it. */
export async function POST(request: Request, { params }: RouteContext) {
  const { id } = await params;
  const viewer = await getViewer();
  if (!viewer) return unauthorized();

  const parsed = await parseJson(request, schema);
  if (!parsed.ok) return parsed.response;

  const supabase = await createClient();
  const { error } = await supabase
    .from("post_feedback")
    .upsert(
      { post_id: id, user_id: viewer.userId, value: parsed.data.value },
      { onConflict: "post_id,user_id" },
    );
  if (error) return refused(error) ?? databaseError("feedback POST", error);

  return summaryResponse(id);
}

/** Remove the caller's rating. */
export async function DELETE(_request: Request, { params }: RouteContext) {
  const { id } = await params;
  const viewer = await getViewer();
  if (!viewer) return unauthorized();

  const supabase = await createClient();
  const { error } = await supabase
    .from("post_feedback")
    .delete()
    .eq("post_id", id)
    .eq("user_id", viewer.userId);
  if (error) return refused(error) ?? databaseError("feedback DELETE", error);

  return summaryResponse(id);
}
