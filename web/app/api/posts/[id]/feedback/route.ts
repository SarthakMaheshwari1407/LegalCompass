import { NextResponse } from "next/server";
import { z } from "zod";

import { getViewer } from "@/lib/auth/session";
import { createClient, hasSupabasePublicEnv } from "@/lib/supabase/server";
import { StoreAPI } from "@/lib/data/store";

const schema = z.object({
  value: z.enum(["useful", "somewhat_useful", "not_useful"]).optional(),
  rating: z.enum(["worked", "failed", "caution", "useful", "not_useful"]).optional(),
  isUseful: z.boolean().optional(),
});

type RouteContext = { params: Promise<{ id: string }> };

export async function POST(request: Request, { params }: RouteContext) {
  const { id } = await params;

  let payload: unknown;
  try {
    payload = await request.json();
  } catch {
    return NextResponse.json({ error: "Request body must be valid JSON." }, { status: 400 });
  }

  const parsed = schema.safeParse(payload);
  if (!parsed.success) {
    return NextResponse.json({ error: "Choose a feedback value." }, { status: 422 });
  }

  let finalValue: "useful" | "somewhat_useful" | "not_useful" = "useful";
  if (parsed.data.value) {
    finalValue = parsed.data.value;
  } else if (parsed.data.rating) {
    if (parsed.data.rating === "worked" || parsed.data.rating === "useful") finalValue = "useful";
    else if (parsed.data.rating === "failed" || parsed.data.rating === "not_useful") finalValue = "not_useful";
    else finalValue = "somewhat_useful";
  } else if (parsed.data.isUseful !== undefined) {
    finalValue = parsed.data.isUseful ? "useful" : "not_useful";
  }

  const viewer = await getViewer();
  const userId = viewer?.userId ?? "demo-user";

  const summary = StoreAPI.setUserFeedback(id, userId, finalValue);

  if (hasSupabasePublicEnv() && viewer?.userId) {
    try {
      const supabase = await createClient();
      await supabase
        .from("post_feedback")
        .upsert(
          { post_id: id, user_id: viewer.userId, value: finalValue },
          { onConflict: "post_id,user_id" },
        );
    } catch (err) {
      console.error("Supabase feedback upsert fallback:", err);
    }
  }

  return NextResponse.json({
    ok: true,
    value: finalValue,
    summary: {
      useful_count: summary.usefulCount,
      somewhat_useful_count: summary.somewhatUsefulCount,
      not_useful_count: summary.notUsefulCount,
      total_count: summary.totalCount,
    },
  });
}

export async function DELETE(_request: Request, { params }: RouteContext) {
  const { id } = await params;
  const viewer = await getViewer();
  const userId = viewer?.userId ?? "demo-user";

  const summary = StoreAPI.setUserFeedback(id, userId, null);

  if (hasSupabasePublicEnv() && viewer?.userId) {
    try {
      const supabase = await createClient();
      await supabase
        .from("post_feedback")
        .delete()
        .eq("post_id", id)
        .eq("user_id", viewer.userId);
    } catch (err) {
      console.error("Supabase feedback delete fallback:", err);
    }
  }

  return NextResponse.json({
    ok: true,
    summary: {
      useful_count: summary.usefulCount,
      somewhat_useful_count: summary.somewhatUsefulCount,
      not_useful_count: summary.notUsefulCount,
      total_count: summary.totalCount,
    },
  });
}
