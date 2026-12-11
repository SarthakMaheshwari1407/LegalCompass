import type { FlatComment } from "@/components/comments/CommentThread";
import type { PeerReview } from "@/components/reviews/PeerReviewCard";
import { createClient, hasSupabasePublicEnv } from "@/lib/supabase/server";
import { StoreAPI } from "@/lib/data/store";
import { DISCUSSION_SEEDS, makeDemoDiscussion } from "@/lib/data/discussionSeeds";
import { MOCK_PEER_REVIEWS } from "@/lib/data/mockData";
import { cookies } from "next/headers";

type RawProfile = { display_name: string; role: string } | Array<{ display_name: string; role: string }> | null;

function firstProfile(value: RawProfile) {
  if (!value) return null;
  return Array.isArray(value) ? value[0] ?? null : value;
}

export async function getPostComments(postId: string): Promise<FlatComment[]> {
  const stored = StoreAPI.getComments(postId);
  if (!hasSupabasePublicEnv()) {
    return stored.length > 0 ? stored : (DISCUSSION_SEEDS[postId] ? makeDemoDiscussion(postId, DISCUSSION_SEEDS[postId]) : []);
  }

  try {
    const supabase = await createClient();
    const primary = await supabase
      .from("comments")
      .select("id, body, created_at, parent_comment_id, is_deleted, is_anonymous, author:profiles(display_name, role)")
      .eq("post_id", postId)
      .eq("flagged", false)
      .order("created_at", { ascending: true });

    let data: unknown = primary.data;
    let error: { message: string } | null = primary.error;

    if (error?.message.includes("is_anonymous")) {
      const fallback = await supabase
        .from("comments")
        .select("id, body, created_at, parent_comment_id, is_deleted, author:profiles(display_name, role)")
        .eq("post_id", postId)
        .eq("flagged", false)
        .order("created_at", { ascending: true });
      data = fallback.data;
      error = fallback.error;
    }

    if (error || !data || (Array.isArray(data) && data.length === 0)) {
      return stored.length > 0 ? stored : (DISCUSSION_SEEDS[postId] ? makeDemoDiscussion(postId, DISCUSSION_SEEDS[postId]) : []);
    }

    const dbComments = (data as Array<{
      id: string;
      body: string;
      created_at: string;
      parent_comment_id: string | null;
      is_deleted: boolean;
      is_anonymous?: boolean;
      author: RawProfile;
    }>).map((row) => {
      const author = firstProfile(row.author as RawProfile);
      const isAnonymous = Boolean(row.is_anonymous);
      return {
        id: row.id as string,
        body: row.is_deleted ? "[removed by a moderator]" : (row.body as string),
        createdAt: row.created_at as string,
        parentCommentId: (row.parent_comment_id as string | null) ?? null,
        authorName: isAnonymous ? "Anonymous" : author?.display_name ?? "Member",
        authorRole: isAnonymous ? null : author?.role ?? null,
        isAnonymous,
        isDeleted: Boolean(row.is_deleted),
        upvotes: (stored.find((c) => c.id === row.id)?.upvotes) ?? 0,
        downvotes: (stored.find((c) => c.id === row.id)?.downvotes) ?? 0,
        score: (stored.find((c) => c.id === row.id)?.score) ?? 0,
      };
    });

    return dbComments;
  } catch {
    return stored.length > 0 ? stored : (DISCUSSION_SEEDS[postId] ? makeDemoDiscussion(postId, DISCUSSION_SEEDS[postId]) : []);
  }
}

export async function getPeerReviews(postId: string): Promise<PeerReview[]> {
  const mockReviews = MOCK_PEER_REVIEWS[postId] ?? [];
  if (!hasSupabasePublicEnv()) return mockReviews;

  try {
    const supabase = await createClient();
    const { data, error } = await supabase
      .from("peer_reviews")
      .select(
        "id, strength, concern, missing_context, risk, recommendation, created_at, reviewer:profiles(display_name, role)",
      )
      .eq("post_id", postId)
      .order("created_at", { ascending: false });

    if (error || !data || data.length === 0) return mockReviews;

    return data.map((row) => {
      const reviewer = firstProfile(row.reviewer as RawProfile);
      return {
        id: row.id as string,
        strength: (row.strength as string | null) ?? null,
        concern: (row.concern as string | null) ?? null,
        missingContext: (row.missing_context as string | null) ?? null,
        risk: (row.risk as string | null) ?? null,
        recommendation: (row.recommendation as string | null) ?? null,
        createdAt: row.created_at as string,
        reviewerName: reviewer?.display_name ?? "Peer reviewer",
      };
    });
  } catch {
    return mockReviews;
  }
}

export type FeedbackSummary = {
  usefulCount: number;
  somewhatUsefulCount: number;
  notUsefulCount: number;
  totalCount: number;
};

export async function getFeedbackSummary(postId: string): Promise<FeedbackSummary> {
  const storeSummary = StoreAPI.getFeedbackSummary(postId);
  if (!hasSupabasePublicEnv()) return storeSummary;

  try {
    const supabase = await createClient();
    const { data, error } = await supabase
      .from("post_feedback_summary")
      .select("useful_count, somewhat_useful_count, not_useful_count, total_count")
      .eq("post_id", postId)
      .maybeSingle();

    if (error || !data) return storeSummary;

    return {
      usefulCount: Number(data.useful_count ?? storeSummary.usefulCount),
      somewhatUsefulCount: Number(data.somewhat_useful_count ?? storeSummary.somewhatUsefulCount),
      notUsefulCount: Number(data.not_useful_count ?? storeSummary.notUsefulCount),
      totalCount: Number(data.total_count ?? storeSummary.totalCount),
    };
  } catch {
    return storeSummary;
  }
}

export type FeedbackValue = "useful" | "somewhat_useful" | "not_useful";

export async function getViewerFeedback(postId: string): Promise<FeedbackValue | null> {
  try {
    const cookieStore = await cookies();
    const demoCookie = cookieStore.get("otr_session")?.value;
    if (demoCookie) {
      try {
        const parsed = JSON.parse(demoCookie);
        if (parsed?.id) {
          return StoreAPI.getUserFeedback(postId, parsed.id);
        }
      } catch {
        // Ignore
      }
    }
  } catch {
    // Ignore
  }

  if (!hasSupabasePublicEnv()) return StoreAPI.getUserFeedback(postId, "demo-user");

  try {
    const supabase = await createClient();
    const { data: claimsData } = await supabase.auth.getClaims();
    const userId = claimsData?.claims?.sub;
    if (!userId) return null;

    const { data } = await supabase
      .from("post_feedback")
      .select("value")
      .eq("post_id", postId)
      .eq("user_id", userId)
      .maybeSingle();

    return (data?.value as FeedbackValue | undefined) ?? null;
  } catch {
    return null;
  }
}

export async function isPinned(postId: string): Promise<boolean> {
  try {
    const cookieStore = await cookies();
    const demoCookie = cookieStore.get("otr_session")?.value;
    if (demoCookie) {
      try {
        const parsed = JSON.parse(demoCookie);
        if (parsed?.id) {
          return StoreAPI.isPinned(postId, parsed.id);
        }
      } catch {
        // Ignore
      }
    }
  } catch {
    // Ignore
  }

  if (!hasSupabasePublicEnv()) return StoreAPI.isPinned(postId);

  try {
    const supabase = await createClient();
    const { data: claimsData } = await supabase.auth.getClaims();
    const userId = claimsData?.claims?.sub;
    if (!userId) return StoreAPI.isPinned(postId);

    const { data } = await supabase
      .from("pins")
      .select("post_id")
      .eq("post_id", postId)
      .eq("user_id", userId)
      .maybeSingle();

    return Boolean(data) || StoreAPI.isPinned(postId, userId);
  } catch {
    return StoreAPI.isPinned(postId);
  }
}
