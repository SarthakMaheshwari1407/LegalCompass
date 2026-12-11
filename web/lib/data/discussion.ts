import type { FlatComment } from "@/components/comments/CommentThread";
import type { PeerReview } from "@/components/reviews/PeerReviewCard";
import { createClient } from "@/lib/supabase/server";

type RawProfile = { display_name: string; role: string } | Array<{ display_name: string; role: string }> | null;

function firstProfile(value: RawProfile) {
  if (!value) return null;
  return Array.isArray(value) ? value[0] ?? null : value;
}

async function getViewerId(supabase: Awaited<ReturnType<typeof createClient>>) {
  const { data } = await supabase.auth.getClaims();
  return data?.claims?.sub ?? null;
}

/** Net score per comment, plus the viewer's own vote, from comment_votes. */
export async function getCommentVotes(
  commentIds: string[],
): Promise<{ scores: Map<string, number>; viewerVotes: Map<string, -1 | 1> }> {
  const scores = new Map<string, number>();
  const viewerVotes = new Map<string, -1 | 1>();
  if (commentIds.length === 0) return { scores, viewerVotes };

  const supabase = await createClient();
  const viewerId = await getViewerId(supabase);
  const { data, error } = await supabase
    .from("comment_votes")
    .select("comment_id, user_id, value")
    .in("comment_id", commentIds);
  if (error) {
    console.error("getCommentVotes:", error);
    return { scores, viewerVotes };
  }

  for (const row of data ?? []) {
    scores.set(row.comment_id, (scores.get(row.comment_id) ?? 0) + row.value);
    if (row.user_id === viewerId) {
      viewerVotes.set(row.comment_id, row.value > 0 ? 1 : -1);
    }
  }
  return { scores, viewerVotes };
}

export async function getPostComments(postId: string): Promise<FlatComment[]> {
  const supabase = await createClient();
  const { data, error } = await supabase
    .from("comments")
    .select("id, body, created_at, parent_comment_id, is_deleted, is_anonymous, author:profiles!comments_author_id_fkey(display_name, role)")
    .eq("post_id", postId)
    .eq("flagged", false)
    .order("created_at", { ascending: true });
  if (error) {
    console.error("getPostComments:", error);
    return [];
  }

  const rows = data ?? [];
  const { scores, viewerVotes } = await getCommentVotes(rows.map((row) => row.id));

  return rows.map((row) => {
    const author = firstProfile(row.author as RawProfile);
    const isAnonymous = row.is_anonymous;
    return {
      id: row.id,
      body: row.is_deleted ? "[removed by a moderator]" : row.body,
      createdAt: row.created_at,
      parentCommentId: row.parent_comment_id ?? null,
      authorName: isAnonymous ? "Anonymous" : author?.display_name ?? "Member",
      authorRole: isAnonymous ? null : author?.role ?? null,
      isAnonymous,
      isDeleted: row.is_deleted,
      score: scores.get(row.id) ?? 0,
      viewerVote: viewerVotes.get(row.id) ?? 0,
    };
  });
}

export async function getPeerReviews(postId: string): Promise<PeerReview[]> {
  const supabase = await createClient();
  const { data, error } = await supabase
    .from("peer_reviews")
    .select(
      "id, strength, concern, missing_context, risk, recommendation, created_at, reviewer:profiles!peer_reviews_reviewer_id_fkey(display_name, role)",
    )
    .eq("post_id", postId)
    .order("created_at", { ascending: false });
  if (error) {
    console.error("getPeerReviews:", error);
    return [];
  }

  return (data ?? []).map((row) => {
    const reviewer = firstProfile(row.reviewer as RawProfile);
    return {
      id: row.id,
      strength: row.strength ?? null,
      concern: row.concern ?? null,
      missingContext: row.missing_context ?? null,
      risk: row.risk ?? null,
      recommendation: row.recommendation ?? null,
      createdAt: row.created_at,
      reviewerName: reviewer?.display_name ?? "Peer reviewer",
    };
  });
}

export type FeedbackSummary = {
  usefulCount: number;
  somewhatUsefulCount: number;
  notUsefulCount: number;
  totalCount: number;
};

const EMPTY_FEEDBACK: FeedbackSummary = {
  usefulCount: 0,
  somewhatUsefulCount: 0,
  notUsefulCount: 0,
  totalCount: 0,
};

export async function getFeedbackSummary(postId: string): Promise<FeedbackSummary> {
  const supabase = await createClient();
  const { data, error } = await supabase
    .from("post_feedback_summary")
    .select("useful_count, somewhat_useful_count, not_useful_count, total_count")
    .eq("post_id", postId)
    .maybeSingle();
  if (error) {
    console.error("getFeedbackSummary:", error);
    return EMPTY_FEEDBACK;
  }
  if (!data) return EMPTY_FEEDBACK;

  return {
    usefulCount: Number(data.useful_count ?? 0),
    somewhatUsefulCount: Number(data.somewhat_useful_count ?? 0),
    notUsefulCount: Number(data.not_useful_count ?? 0),
    totalCount: Number(data.total_count ?? 0),
  };
}

export type FeedbackValue = "useful" | "somewhat_useful" | "not_useful";

export async function getViewerFeedback(postId: string): Promise<FeedbackValue | null> {
  const supabase = await createClient();
  const userId = await getViewerId(supabase);
  if (!userId) return null;

  const { data, error } = await supabase
    .from("post_feedback")
    .select("value")
    .eq("post_id", postId)
    .eq("user_id", userId)
    .maybeSingle();
  if (error) {
    console.error("getViewerFeedback:", error);
    return null;
  }
  return (data?.value as FeedbackValue | undefined) ?? null;
}

export async function isPinned(postId: string): Promise<boolean> {
  const supabase = await createClient();
  const userId = await getViewerId(supabase);
  if (!userId) return false;

  const { data, error } = await supabase
    .from("pins")
    .select("post_id")
    .eq("post_id", postId)
    .eq("user_id", userId)
    .maybeSingle();
  if (error) {
    console.error("isPinned:", error);
    return false;
  }
  return Boolean(data);
}
