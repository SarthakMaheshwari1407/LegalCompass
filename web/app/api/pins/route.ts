import { NextResponse } from "next/server";
import { z } from "zod";
import { getViewer } from "@/lib/auth/session";
import { createClient, hasSupabasePublicEnv } from "@/lib/supabase/server";
import { StoreAPI } from "@/lib/data/store";

const schema = z.object({
  post_id: z.string().min(1).optional(),
  postId: z.string().min(1).optional(),
});

export async function GET(request: Request) {
  const { searchParams } = new URL(request.url);
  const postId = searchParams.get("post_id") || searchParams.get("postId");
  const viewer = await getViewer();
  const userId = viewer?.userId ?? "demo-user";

  if (postId) {
    const isPinned = StoreAPI.isPinned(postId, userId);
    return NextResponse.json({ ok: true, post_id: postId, postId, is_pinned: isPinned, pinned: isPinned });
  }

  const pinnedIds = StoreAPI.getPinnedPostIds(userId);
  return NextResponse.json(pinnedIds);
}

export async function POST(request: Request) {
  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: "Invalid JSON body." }, { status: 400 });
  }

  const parsed = schema.safeParse(body);
  if (!parsed.success) {
    return NextResponse.json({ error: "post_id is required." }, { status: 422 });
  }

  const postId = parsed.data.post_id || parsed.data.postId;
  if (!postId) {
    return NextResponse.json({ error: "postId or post_id is required." }, { status: 422 });
  }

  const viewer = await getViewer();
  const userId = viewer?.userId ?? "demo-user";

  const isPinned = StoreAPI.togglePin(postId, userId);

  if (hasSupabasePublicEnv() && viewer?.userId) {
    try {
      const supabase = await createClient();
      if (isPinned) {
        await supabase.from("pins").upsert({ post_id: postId, user_id: viewer.userId }, { onConflict: "post_id,user_id" });
      } else {
        await supabase.from("pins").delete().eq("post_id", postId).eq("user_id", viewer.userId);
      }
    } catch (err) {
      console.error("Supabase pin update fallback:", err);
    }
  }

  return NextResponse.json({ ok: true, post_id: postId, postId, is_pinned: isPinned, pinned: isPinned });
}

export async function DELETE(request: Request) {
  const { searchParams } = new URL(request.url);
  const postId = searchParams.get("post_id");
  if (!postId) {
    return NextResponse.json({ error: "post_id is required." }, { status: 422 });
  }

  const viewer = await getViewer();
  const userId = viewer?.userId ?? "demo-user";

  if (StoreAPI.isPinned(postId, userId)) {
    StoreAPI.togglePin(postId, userId);
  }

  if (hasSupabasePublicEnv() && viewer?.userId) {
    try {
      const supabase = await createClient();
      await supabase.from("pins").delete().eq("post_id", postId).eq("user_id", viewer.userId);
    } catch (err) {
      console.error("Supabase pin delete fallback:", err);
    }
  }

  return NextResponse.json({ ok: true, post_id: postId, is_pinned: false });
}
