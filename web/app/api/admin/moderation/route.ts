import { NextResponse } from "next/server";
import { z } from "zod";

import { parseJson } from "@/lib/api/parse";
import { databaseError, forbidden, getViewer } from "@/lib/auth/session";
import { createClient } from "@/lib/supabase/server";
import type { PostStatus } from "@/types/database.types";

const schema = z
  .object({
    id: z.string().uuid("A valid post id is required."),
    action: z.enum(["approve", "reject", "changes"]),
    note: z.string().trim().max(4000).optional(),
  })
  .refine((value) => value.action === "approve" || Boolean(value.note), {
    message: "Add a note explaining the decision.",
  });

const STATUS: Record<"approve" | "reject" | "changes", PostStatus> = {
  approve: "approved",
  reject: "rejected",
  changes: "changes_requested",
};

/** Approve, reject, or request changes on a post awaiting moderation. */
export async function POST(request: Request) {
  const viewer = await getViewer();
  if (!viewer?.isAdmin) {
    return forbidden("Admin privilege is required to moderate submissions.");
  }

  const parsed = await parseJson(request, schema);
  if (!parsed.ok) return parsed.response;
  const { id, action, note } = parsed.data;

  const status = STATUS[action];
  const update =
    action === "approve"
      ? { status, approved_by: viewer.userId, approved_at: new Date().toISOString(), admin_notes: null }
      : { status, approved_by: null, approved_at: null, admin_notes: note ?? null };

  const supabase = await createClient();
  const { data, error } = await supabase.from("posts").update(update).eq("id", id).select("id");
  if (error) return databaseError("admin moderation", error);
  if (!data || data.length === 0) {
    return NextResponse.json({ error: "That post does not exist." }, { status: 404 });
  }

  return NextResponse.json({ ok: true, status });
}
