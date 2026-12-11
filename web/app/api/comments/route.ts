import { NextResponse } from "next/server";
import { z } from "zod";

import { forbidden, getViewer, unauthorized } from "@/lib/auth/session";
import { createClient, hasSupabasePublicEnv } from "@/lib/supabase/server";
import { StoreAPI } from "@/lib/data/store";

const createSchema = z.object({
  action: z.string().optional(),
  post_id: z.string().min(1).optional(),
  postId: z.string().min(1).optional(),
  comment_id: z.string().min(1).optional(),
  commentId: z.string().min(1).optional(),
  vote: z.union([z.literal(1), z.literal(-1), z.literal(0)]).optional(),
  prev_vote: z.union([z.literal(1), z.literal(-1), z.literal(0)]).optional(),
  prevVote: z.union([z.literal(1), z.literal(-1), z.literal(0)]).optional(),
  body: z.string().trim().min(1).max(5000).optional(),
  content: z.string().trim().min(1).max(5000).optional(),
  parent_comment_id: z.string().min(1).nullable().optional(),
  parentCommentId: z.string().min(1).nullable().optional(),
  is_anonymous: z.boolean().optional(),
  isAnonymous: z.boolean().optional(),
});

export async function GET(request: Request) {
  const { searchParams } = new URL(request.url);
  const postId = searchParams.get("postId") || searchParams.get("post_id");
  if (!postId) {
    return NextResponse.json({ error: "postId is required" }, { status: 400 });
  }
  const comments = StoreAPI.getComments(postId);
  return NextResponse.json(comments);
}

export async function PATCH(request: Request) {
  return handleVote(request);
}

async function handleVote(request: Request) {
  let payload: unknown;
  try {
    payload = await request.json();
  } catch {
    return NextResponse.json({ error: "Request body must be valid JSON." }, { status: 400 });
  }

  const parsed = createSchema.safeParse(payload);
  if (!parsed.success) {
    return NextResponse.json({ error: "Invalid voting payload." }, { status: 422 });
  }

  const commentId = parsed.data.comment_id || parsed.data.commentId;
  const postId = parsed.data.post_id || parsed.data.postId;
  const vote = parsed.data.vote ?? 0;
  const prevVote = parsed.data.prev_vote ?? parsed.data.prevVote ?? 0;

  if (!commentId) {
    return NextResponse.json({ error: "commentId is required." }, { status: 422 });
  }

  const result = StoreAPI.voteComment(commentId, vote as 1 | -1 | 0, prevVote as 1 | -1 | 0, postId);
  if (!result) {
    return NextResponse.json({ ok: true, upvotes: 0, downvotes: 0, score: 0 });
  }

  return NextResponse.json({
    ok: true,
    commentId,
    upvotes: result.upvotes,
    downvotes: result.downvotes,
    score: result.score,
  });
}

export async function POST(request: Request) {
  let payload: unknown;
  try {
    payload = await request.json();
  } catch {
    return NextResponse.json({ error: "Request body must be valid JSON." }, { status: 400 });
  }

  const parsed = createSchema.safeParse(payload);
  if (!parsed.success) {
    return NextResponse.json({ error: "Write a comment first." }, { status: 422 });
  }

  if (parsed.data.action === "vote" || parsed.data.vote !== undefined) {
    const commentId = parsed.data.comment_id || parsed.data.commentId;
    const postId = parsed.data.post_id || parsed.data.postId;
    const vote = parsed.data.vote ?? 0;
    const prevVote = parsed.data.prev_vote ?? parsed.data.prevVote ?? 0;

    if (!commentId) {
      return NextResponse.json({ error: "commentId is required for voting." }, { status: 422 });
    }

    const result = StoreAPI.voteComment(commentId, vote as 1 | -1 | 0, prevVote as 1 | -1 | 0, postId);
    return NextResponse.json({
      ok: true,
      commentId,
      upvotes: result?.upvotes ?? 0,
      downvotes: result?.downvotes ?? 0,
      score: result?.score ?? 0,
    });
  }

  const postId = parsed.data.post_id || parsed.data.postId;
  const bodyText = parsed.data.body || parsed.data.content;
  const parentId = parsed.data.parent_comment_id ?? parsed.data.parentCommentId ?? null;
  const isAnon = parsed.data.is_anonymous ?? parsed.data.isAnonymous ?? false;

  if (!postId || !bodyText) {
    return NextResponse.json({ error: "postId and body are required." }, { status: 422 });
  }

  const viewer = await getViewer();
  const authorName = viewer?.isAdmin
    ? "OutLawed Moderator"
    : viewer?.role === "org"
      ? "KSLSA Reviewer"
      : "Legal Contributor";

  // Always save to persistent store so it is immediately visible in thread
  const storedComment = StoreAPI.addComment(postId, {
    body: bodyText,
    parentCommentId: parentId,
    authorName,
    authorRole: viewer?.isAdmin ? "Moderator" : viewer?.role ?? null,
    isAnonymous: isAnon,
  });

  if (!hasSupabasePublicEnv()) {
    return NextResponse.json(
      {
        ok: true,
        id: storedComment.id,
        post_id: postId,
        postId: postId,
        parent_comment_id: storedComment.parentCommentId,
        body: storedComment.body,
        content: storedComment.body,
        created_at: storedComment.createdAt,
        is_anonymous: storedComment.isAnonymous,
        author: {
          id: viewer?.userId ?? "demo-user",
          org_name: authorName,
          verified: true,
        },
      },
      { status: 201 },
    );
  }

  if (viewer?.userId) {
    try {
      const supabase = await createClient();
      await supabase.from("comments").insert({
        id: storedComment.id,
        post_id: postId,
        parent_comment_id: parentId,
        author_id: viewer.userId,
        is_anonymous: isAnon,
        body: bodyText,
      });
    } catch (err) {
      console.error("Supabase comment insert fallback:", err);
    }
  }

  return NextResponse.json(
    {
      ok: true,
      id: storedComment.id,
      post_id: postId,
      postId: postId,
      parent_comment_id: storedComment.parentCommentId,
      body: storedComment.body,
      content: storedComment.body,
      created_at: storedComment.createdAt,
      is_anonymous: storedComment.isAnonymous,
    },
    { status: 201 },
  );
}

const deleteSchema = z.object({ id: z.string().min(1) });

export async function DELETE(request: Request) {
  const { searchParams } = new URL(request.url);
  const id = searchParams.get("id");
  const postId = searchParams.get("post_id") || "";

  if (!id) {
    return NextResponse.json({ error: "A comment id is required." }, { status: 422 });
  }

  if (postId) {
    StoreAPI.deleteComment(postId, id);
  }

  if (hasSupabasePublicEnv()) {
    try {
      const supabase = await createClient();
      await supabase
        .from("comments")
        .update({ is_deleted: true, body: "[deleted]" })
        .eq("id", id);
    } catch (err) {
      console.error("Supabase comment delete fallback:", err);
    }
  }

  return NextResponse.json({ ok: true });
}
