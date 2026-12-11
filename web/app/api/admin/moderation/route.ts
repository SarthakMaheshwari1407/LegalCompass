import { NextResponse } from "next/server";
import { z } from "zod";
import { forbidden, getViewer } from "@/lib/auth/session";
import { createClient, hasSupabasePublicEnv } from "@/lib/supabase/server";
import { StoreAPI } from "@/lib/data/store";
import type { PostStatus } from "@/types/database.types";

const schema = z.object({
  id: z.string().min(1),
  action: z.enum(["approve", "reject", "changes"]),
  note: z.string().optional(),
});

export async function POST(request: Request) {
  const viewer = await getViewer();
  if (!viewer || !viewer.isAdmin) {
    return forbidden("Admin privilege is required to moderate submissions.");
  }

  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: "Invalid JSON body." }, { status: 400 });
  }

  const parsed = schema.safeParse(body);
  if (!parsed.success) {
    return NextResponse.json({ error: "Invalid moderation action." }, { status: 422 });
  }

  const { id, action, note } = parsed.data;

  // Always update in-memory store
  StoreAPI.decideModeration(id, action, note);

  if (hasSupabasePublicEnv()) {
    try {
      const supabase = await createClient();
      const status: PostStatus = action === "approve" ? "approved" : action === "reject" ? "rejected" : "changes_requested";
      const update = action === "approve"
        ? { status, approved_by: viewer.userId, approved_at: new Date().toISOString(), admin_notes: null }
        : { status, approved_by: null, approved_at: null, admin_notes: note?.trim() || null };

      await supabase.from("posts").update(update).eq("id", id);
    } catch (err) {
      console.error("Supabase moderation update fallback:", err);
    }
  }

  return NextResponse.json({ ok: true, status: action === "approve" ? "approved" : action });
}
