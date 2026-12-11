import { NextResponse } from "next/server";
import { z } from "zod";

import { parseJson } from "@/lib/api/parse";
import { databaseError, getViewer, unauthorized } from "@/lib/auth/session";
import { getCommentVotes } from "@/lib/data/discussion";
import { createClient } from "@/lib/supabase/server";

const voteSchema = z.object({
  comment_id: z.string().uuid("comment_id must be a valid id."),
  vote: z.union([z.literal(1), z.literal(-1), z.literal(0)]),
});

/**
 * Set the caller's vote on a comment: 1 (up), -1 (down) or 0 (remove).
 * One row per (comment, user) in comment_votes, so voting twice can't
 * double-count. RLS limits voting to the org and reviewer roles.
 * Returns the comment's new net score.
 */
export async function POST(request: Request) {
  const viewer = await getViewer();
  if (!viewer) return unauthorized();

  const parsed = await parseJson(request, voteSchema);
  if (!parsed.ok) return parsed.response;
  const { comment_id, vote } = parsed.data;

  const supabase = await createClient();
  const { error } =
    vote === 0
      ? await supabase
          .from("comment_votes")
          .delete()
          .eq("comment_id", comment_id)
          .eq("user_id", viewer.userId)
      : await supabase
          .from("comment_votes")
          .upsert(
            { comment_id, user_id: viewer.userId, value: vote },
            { onConflict: "comment_id,user_id" },
          );

  if (error) {
    if (error.code === "42501") {
      return NextResponse.json(
        { error: "Only verified organizations and reviewers can vote." },
        { status: 403 },
      );
    }
    return databaseError("comment vote", error);
  }

  const { scores } = await getCommentVotes([comment_id]);
  return NextResponse.json({ score: scores.get(comment_id) ?? 0 });
}
