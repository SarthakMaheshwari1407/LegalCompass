import {
  MOCK_POSTS,
  MOCK_PENDING_MODERATION,
  MOCK_VERIFICATION_REQUESTS,
  MOCK_INGESTION_ROWS,
  MOCK_REPORTS,
  MOCK_ORGANIZATIONS,
  MOCK_PEER_REVIEWS,
} from "@/lib/data/mockData";
import { DISCUSSION_SEEDS, makeDemoDiscussion } from "@/lib/data/discussionSeeds";
import type { FlatComment } from "@/components/comments/CommentThread";
import type { InsightPost } from "@/types/insight";
import type { ModerationPost } from "@/types/moderation";
import type { VerificationRequestRow } from "@/components/admin/VerificationQueue";
import type { IngestionRow } from "@/components/admin/IngestionQueueTable";

// Server-side persistent singleton in globalThis so state persists across hot-reloads and requests
interface OTRDataState {
  posts: InsightPost[];
  comments: Record<string, FlatComment[]>;
  ratings: Record<string, { useful: number; somewhat_useful: number; not_useful: number; total: number }>;
  userRatings: Record<string, Record<string, "useful" | "somewhat_useful" | "not_useful">>; // postId -> userId -> rating
  userPins: Record<string, Set<string>>; // userId -> Set of postIds
  globalPins: Set<string>;
  verifications: VerificationRequestRow[];
  ingestionQueue: IngestionRow[];
  moderationPosts: ModerationPost[];
  reports: Array<{
    id: string;
    target_kind: string;
    target_id: string;
    reason: string;
    description: string | null;
    status: string;
    created_at: string;
  }>;
}

const globalForOTR = globalThis as unknown as { __otr_store__?: OTRDataState };

function initDefaultStore(): OTRDataState {
  const initialComments: Record<string, FlatComment[]> = {};
  for (const [postId, seed] of Object.entries(DISCUSSION_SEEDS)) {
    initialComments[postId] = makeDemoDiscussion(postId, seed);
  }

  const initialRatings: Record<string, { useful: number; somewhat_useful: number; not_useful: number; total: number }> = {};
  for (const post of MOCK_POSTS) {
    initialRatings[post.id] = {
      useful: post.usefulCount || 24,
      somewhat_useful: 3,
      not_useful: 1,
      total: (post.usefulCount || 24) + 4,
    };
  }

  return {
    posts: [...MOCK_POSTS],
    comments: initialComments,
    ratings: initialRatings,
    userRatings: {},
    userPins: {},
    globalPins: new Set<string>([MOCK_POSTS[0]?.id].filter(Boolean)),
    verifications: [...MOCK_VERIFICATION_REQUESTS],
    ingestionQueue: [...MOCK_INGESTION_ROWS],
    moderationPosts: [...MOCK_PENDING_MODERATION],
    reports: [...MOCK_REPORTS],
  };
}

if (!globalForOTR.__otr_store__) {
  globalForOTR.__otr_store__ = initDefaultStore();
}

export const otrStore = globalForOTR.__otr_store__;

// Helper accessor and modifier methods
export const StoreAPI = {
  // Posts
  getAllPosts(): InsightPost[] {
    return otrStore.posts;
  },
  getPostById(id: string): InsightPost | null {
    return otrStore.posts.find((p) => p.id === id) ?? null;
  },
  addPost(post: InsightPost): InsightPost {
    otrStore.posts.unshift(post);
    if (!otrStore.comments[post.id]) {
      otrStore.comments[post.id] = [];
    }
    if (!otrStore.ratings[post.id]) {
      otrStore.ratings[post.id] = { useful: 0, somewhat_useful: 0, not_useful: 0, total: 0 };
    }
    return post;
  },
  updatePost(id: string, partial: Partial<InsightPost>): InsightPost | null {
    const idx = otrStore.posts.findIndex((p) => p.id === id);
    if (idx === -1) return null;
    otrStore.posts[idx] = { ...otrStore.posts[idx], ...partial };
    return otrStore.posts[idx];
  },

  // Comments
  getComments(postId: string): FlatComment[] {
    return otrStore.comments[postId] ?? [];
  },
  addComment(
    postId: string,
    comment: {
      id?: string;
      body: string;
      parentCommentId?: string | null;
      authorName: string;
      authorRole?: string | null;
      isAnonymous?: boolean;
    },
  ): FlatComment {
    if (!otrStore.comments[postId]) {
      otrStore.comments[postId] = [];
    }
    const newComment: FlatComment = {
      id: comment.id || crypto.randomUUID(),
      body: comment.body,
      createdAt: new Date().toISOString(),
      parentCommentId: comment.parentCommentId ?? null,
      authorName: comment.isAnonymous ? "Anonymous" : comment.authorName,
      authorRole: comment.isAnonymous ? null : comment.authorRole ?? null,
      isAnonymous: Boolean(comment.isAnonymous),
      isDeleted: false,
      upvotes: 0,
      downvotes: 0,
      score: 0,
    };
    otrStore.comments[postId].push(newComment);

    // Update commentCount on the post
    const post = otrStore.posts.find((p) => p.id === postId);
    if (post) {
      post.commentCount = (post.commentCount || 0) + 1;
    }
    return newComment;
  },
  voteComment(
    commentId: string,
    vote: 1 | -1 | 0,
    prevVote: 1 | -1 | 0 = 0,
    postId?: string,
  ): { upvotes: number; downvotes: number; score: number } | null {
    let target: FlatComment | undefined;
    if (postId && otrStore.comments[postId]) {
      target = otrStore.comments[postId].find((c) => c.id === commentId);
    }
    if (!target) {
      for (const comments of Object.values(otrStore.comments)) {
        target = comments.find((c) => c.id === commentId);
        if (target) break;
      }
    }
    if (!target) return null;

    target.upvotes = target.upvotes ?? 0;
    target.downvotes = target.downvotes ?? 0;

    // Revert previous vote
    if (prevVote === 1) {
      target.upvotes = Math.max(0, target.upvotes - 1);
    } else if (prevVote === -1) {
      target.downvotes = Math.max(0, target.downvotes - 1);
    }

    // Apply new vote
    if (vote === 1) {
      target.upvotes = target.upvotes + 1;
    } else if (vote === -1) {
      target.downvotes = target.downvotes + 1;
    }

    target.score = target.upvotes - target.downvotes;
    return {
      upvotes: target.upvotes,
      downvotes: target.downvotes,
      score: target.score,
    };
  },
  deleteComment(postId: string, commentId: string): boolean {
    const list = otrStore.comments[postId];
    if (!list) return false;
    const target = list.find((c) => c.id === commentId);
    if (target) {
      target.isDeleted = true;
      target.body = "[removed by a moderator]";
      return true;
    }
    return false;
  },

  // Ratings / Feedback
  getFeedbackSummary(postId: string) {
    const existing = otrStore.ratings[postId];
    if (existing) {
      return {
        usefulCount: existing.useful,
        somewhatUsefulCount: existing.somewhat_useful,
        notUsefulCount: existing.not_useful,
        totalCount: existing.total,
      };
    }
    return {
      usefulCount: 16,
      somewhatUsefulCount: 2,
      notUsefulCount: 0,
      totalCount: 18,
    };
  },
  getUserFeedback(postId: string, userId: string): "useful" | "somewhat_useful" | "not_useful" | null {
    return otrStore.userRatings[postId]?.[userId] ?? null;
  },
  setUserFeedback(postId: string, userId: string, value: "useful" | "somewhat_useful" | "not_useful" | null) {
    if (!otrStore.ratings[postId]) {
      otrStore.ratings[postId] = { useful: 0, somewhat_useful: 0, not_useful: 0, total: 0 };
    }
    if (!otrStore.userRatings[postId]) {
      otrStore.userRatings[postId] = {};
    }

    const prev = otrStore.userRatings[postId][userId];
    if (prev) {
      otrStore.ratings[postId][prev] = Math.max(0, otrStore.ratings[postId][prev] - 1);
      otrStore.ratings[postId].total = Math.max(0, otrStore.ratings[postId].total - 1);
    }

    if (value) {
      otrStore.userRatings[postId][userId] = value;
      otrStore.ratings[postId][value] = (otrStore.ratings[postId][value] || 0) + 1;
      otrStore.ratings[postId].total = (otrStore.ratings[postId].total || 0) + 1;
    } else {
      delete otrStore.userRatings[postId][userId];
    }

    // Update post usefulCount
    const post = otrStore.posts.find((p) => p.id === postId);
    if (post) {
      post.usefulCount = otrStore.ratings[postId].useful;
    }

    return this.getFeedbackSummary(postId);
  },

  // Pins / Bookmarks
  isPinned(postId: string, userId?: string): boolean {
    if (userId && otrStore.userPins[userId]) {
      return otrStore.userPins[userId].has(postId);
    }
    return otrStore.globalPins.has(postId);
  },
  togglePin(postId: string, userId?: string): boolean {
    if (userId) {
      if (!otrStore.userPins[userId]) {
        otrStore.userPins[userId] = new Set();
      }
      const set = otrStore.userPins[userId];
      if (set.has(postId)) {
        set.delete(postId);
        return false;
      } else {
        set.add(postId);
        return true;
      }
    }
    if (otrStore.globalPins.has(postId)) {
      otrStore.globalPins.delete(postId);
      return false;
    } else {
      otrStore.globalPins.add(postId);
      return true;
    }
  },
  getPinnedPostIds(userId?: string): string[] {
    if (userId && otrStore.userPins[userId]) {
      return Array.from(otrStore.userPins[userId]);
    }
    return Array.from(otrStore.globalPins);
  },

  // Verifications
  getVerifications(): VerificationRequestRow[] {
    return otrStore.verifications;
  },
  addVerificationRequest(req: {
    profileId: string;
    requestType: "organization" | "peer_reviewer";
    displayName: string;
    payload: Record<string, unknown>;
  }): VerificationRequestRow {
    const row: VerificationRequestRow = {
      id: "verif-" + Date.now(),
      profileId: req.profileId,
      requestType: req.requestType,
      displayName: req.displayName,
      payload: req.payload,
      createdAt: new Date().toISOString(),
    };
    otrStore.verifications.unshift(row);
    return row;
  },
  decideVerification(id: string, approve: boolean): boolean {
    const idx = otrStore.verifications.findIndex((v) => v.id === id);
    if (idx === -1) return false;
    const req = otrStore.verifications[idx];
    otrStore.verifications.splice(idx, 1);

    if (approve && req.requestType === "organization") {
      const orgName = (req.payload.org_name as string) || req.displayName;
      MOCK_ORGANIZATIONS[req.profileId] = {
        id: req.profileId,
        name: orgName,
        description: (req.payload.description as string) || "Verified legal aid organization",
        verified: true,
        sectors: ["Access to Justice", "Legal Aid Training"],
        publishedInsightCount: 0,
        usefulPercentage: 100,
      };
    }
    return true;
  },

  // Moderation Queue
  getModerationPosts(): ModerationPost[] {
    return otrStore.moderationPosts;
  },
  addModerationPost(post: ModerationPost): ModerationPost {
    otrStore.moderationPosts.unshift(post);
    return post;
  },
  decideModeration(
    id: string,
    action: "approve" | "reject" | "changes",
    note?: string,
  ): boolean {
    const idx = otrStore.moderationPosts.findIndex((m) => m.id === id);
    if (idx === -1) return false;
    const post = otrStore.moderationPosts[idx];

    if (action === "approve") {
      otrStore.moderationPosts.splice(idx, 1);
      // Publish to live posts
      this.addPost({
        id: post.id,
        isAnonymous: false,
        title: post.title,
        problem: post.problem,
        context: "Extracted from verified organization submission and peer review notes.",
        approach: "Implemented localized field protocol with procedural safeguards and regular supervisory reviews.",
        evidenceOutcome: "Demonstrated positive field outcomes and strengthened DLSA community coordination.",
        whatWorked: "Standardized intake documentation and structured frontline coordination.",
        whatFailed: "Informal, unmonitored communication channels.",
        whyWorkedOrFailed: "Clear role definition and institutional backing ensure consistency.",
        conditions: "Requires dedicated paralegal volunteers and DLSA backing.",
        cautions: "Avoid multi-role overload without administrative recognition.",
        wouldDoDifferently: "Establish standing coordination desk early.",
        keyTakeaway: post.keyTakeaway,
        tldr: post.keyTakeaway,
        imageUrl: "/case-images/plv-identity-workers.webp",
        tags: ["Legal Aid", "Field Note", "DLSA"],
        sectors: ["Access to Justice"],
        targetGroups: ["Community Litigants", "Frontline Workers"],
        geography: "Karnataka, India",
        createdAt: new Date().toISOString(),
        usefulCount: 0,
        commentCount: 0,
        organization: {
          id: "org-" + post.organizationName.toLowerCase().replace(/[^a-z0-9]/g, "-"),
          name: post.organizationName,
          verified: true,
          sectors: ["Access to Justice"],
          publishedInsightCount: 1,
          usefulPercentage: 100,
        },
      });
      return true;
    } else if (action === "reject") {
      otrStore.moderationPosts.splice(idx, 1);
      return true;
    } else {
      post.status = "changes_requested";
      return true;
    }
  },

  // Ingestion Queue
  getIngestionQueue(): IngestionRow[] {
    return otrStore.ingestionQueue;
  },
  clearIngestion(id: string): boolean {
    const idx = otrStore.ingestionQueue.findIndex((i) => i.id === id);
    if (idx === -1) return false;
    otrStore.ingestionQueue.splice(idx, 1);
    return true;
  },
};
