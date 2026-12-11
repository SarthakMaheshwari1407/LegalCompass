import { NextResponse } from "next/server";
import { z } from "zod";

import { parseJson } from "@/lib/api/parse";
import { databaseError, getViewer, unauthorized } from "@/lib/auth/session";
import { createClient } from "@/lib/supabase/server";

const pinSchema = z.object({
  post_id: z.string().uuid("post_id must be a valid id."),
  pinned: z.boolean(),
});

/** The caller's pinned post ids. */
export async function GET() {
  const viewer = await getViewer();
  if (!viewer) return unauthorized();

  const supabase = await createClient();
  const { data, error } = await supabase
    .from("pins")
    .select("post_id")
    .eq("user_id", viewer.userId);
  if (error) return databaseError("pins GET", error);

  return NextResponse.json({ pinned_post_ids: (data ?? []).map((row) => row.post_id) });
}

/**
 * Pin or unpin a post: `{ post_id, pinned: true | false }`.
 * Setting an explicit state (instead of toggling) makes a double-click or a
 * retried request harmless. RLS limits pins to the org and reviewer roles.
 */
export async function POST(request: Request) {
  const viewer = await getViewer();
  if (!viewer) return unauthorized();

  const parsed = await parseJson(request, pinSchema);
  if (!parsed.ok) return parsed.response;
  const { post_id, pinned } = parsed.data;

  const supabase = await createClient();
  const { error } = pinned
    ? await supabase
        .from("pins")
        .upsert({ user_id: viewer.userId, post_id }, { onConflict: "user_id,post_id" })
    : await supabase.from("pins").delete().eq("user_id", viewer.userId).eq("post_id", post_id);

  if (error) {
    if (error.code === "42501") {
      return NextResponse.json(
        { error: "Only verified organizations and reviewers can pin posts." },
        { status: 403 },
      );
    }
    return databaseError("pins POST", error);
  }
  return NextResponse.json({ is_pinned: pinned });
}
