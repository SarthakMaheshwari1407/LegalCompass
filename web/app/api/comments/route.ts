import { NextResponse } from "next/server";
import { z } from "zod";

import { parseJson } from "@/lib/api/parse";
import { databaseError, getViewer, unauthorized } from "@/lib/auth/session";
import { createClient } from "@/lib/supabase/server";

const createSchema = z.object({
  post_id: z.string().uuid("post_id must be a valid id."),
  body: z.string().trim().min(1, "Write a comment first.").max(5000),
  parent_comment_id: z.string().uuid().nullable().default(null),
  is_anonymous: z.boolean().default(false),
});

/**
 * Add a comment. RLS (comments_insert) decides who may comment: the author
 * must be the caller, hold the org or reviewer role, and be able to see the
 * post. The author name always comes from the caller's real profile.
 */
export async function POST(request: Request) {
  const viewer = await getViewer();
  if (!viewer) return unauthorized();

  const parsed = await parseJson(request, createSchema);
  if (!parsed.ok) return parsed.response;
  const { post_id, body, parent_comment_id, is_anonymous } = parsed.data;

  const supabase = await createClient();
  const { data, error } = await supabase
    .from("comments")
    .insert({
      post_id,
      author_id: viewer.userId,
      body,
      parent_comment_id,
      is_anonymous,
    })
    .select("id, created_at")
    .single();

  if (error) {
    // 42501 = RLS refused the row (wrong role, or the post isn't visible).
    if (error.code === "42501") {
      return NextResponse.json(
        { error: "Only verified organizations and reviewers can comment on this post." },
        { status: 403 },
      );
    }
    return databaseError("comments POST", error);
  }

  return NextResponse.json({ id: data.id, created_at: data.created_at }, { status: 201 });
}

/**
 * Soft-delete a comment: `DELETE /api/comments?id=<uuid>`.
 * RLS only lets the author (with an org/reviewer role) or an admin update it.
 */
export async function DELETE(request: Request) {
  const viewer = await getViewer();
  if (!viewer) return unauthorized();

  const id = new URL(request.url).searchParams.get("id");
  if (!id || !z.string().uuid().safeParse(id).success) {
    return NextResponse.json({ error: "A valid comment id is required." }, { status: 422 });
  }

  const supabase = await createClient();
  const { data, error } = await supabase
    .from("comments")
    .update({ is_deleted: true })
    .eq("id", id)
    .select("id");

  if (error) return databaseError("comments DELETE", error);
  // RLS filters out rows the caller may not update, so 0 rows = not allowed.
  if (!data || data.length === 0) {
    return NextResponse.json(
      { error: "Comment not found, or you are not allowed to delete it." },
      { status: 404 },
    );
  }
  return NextResponse.json({ ok: true });
}
