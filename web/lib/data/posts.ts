import { createClient } from "@/lib/supabase/server";
import type { InsightPost, OrganizationSummary } from "@/types/insight";

type RawOrganization = {
  id: string;
  org_name: string;
  description: string | null;
  verified: boolean;
  sectors: string[];
  published_insight_count: number;
  useful_percentage: number | string | null;
};

type RawPost = {
  id: string;
  is_anonymous: boolean;
  title: string;
  problem: string;
  context: string;
  approach: string;
  evidence_outcome: string;
  what_worked: string | null;
  what_failed: string | null;
  why_worked_or_failed: string | null;
  conditions: string | null;
  cautions: string | null;
  would_do_differently: string | null;
  key_takeaway: string;
  tldr: string | null;
  image_url: string | null;
  tags: string[];
  sector: string[];
  target_group: string[];
  geography: string | null;
  created_at: string;
  organization: RawOrganization | RawOrganization[];
  comments: Array<{ count: number }>;
};

// RLS decides which posts (and which comments in the count) the viewer sees.
const POST_SELECT = `
  id, is_anonymous, title, problem, context, approach, evidence_outcome,
  what_worked, what_failed, why_worked_or_failed, conditions,
  cautions, would_do_differently, key_takeaway, tldr, image_url, tags,
  sector, target_group, geography, created_at,
  organization:organizations (
    id, org_name, description, verified, sectors,
    published_insight_count, useful_percentage
  ),
  comments(count)
`;

function toOrganization(raw: RawOrganization): OrganizationSummary {
  return {
    id: raw.id,
    name: raw.org_name,
    description: raw.description,
    verified: raw.verified,
    sectors: raw.sectors ?? [],
    publishedInsightCount: raw.published_insight_count ?? 0,
    usefulPercentage:
      raw.useful_percentage === null ? null : Number(raw.useful_percentage),
  };
}

type ViewerState = {
  usefulCounts: Map<string, number>;
  pinnedIds: Set<string>;
  usefulIds: Set<string>;
};

function toPost(raw: RawPost, state: ViewerState): InsightPost {
  const sourceOrganization = Array.isArray(raw.organization)
    ? raw.organization[0]
    : raw.organization;
  const maskOrganization = raw.is_anonymous && process.env.PORTAL_MODE !== "admin";
  const organization: OrganizationSummary = maskOrganization
    ? {
        id: "anonymous",
        name: "Anonymous verified organization",
        description: "Identity withheld publicly for participant safety.",
        verified: true,
        sectors: [],
        publishedInsightCount: 0,
        usefulPercentage: null,
      }
    : toOrganization(sourceOrganization);

  return {
    id: raw.id,
    isAnonymous: raw.is_anonymous,
    title: raw.title,
    problem: raw.problem,
    context: raw.context,
    approach: raw.approach,
    evidenceOutcome: raw.evidence_outcome,
    whatWorked: raw.what_worked,
    whatFailed: raw.what_failed,
    whyWorkedOrFailed: raw.why_worked_or_failed,
    conditions: raw.conditions,
    cautions: raw.cautions,
    wouldDoDifferently: raw.would_do_differently,
    keyTakeaway: raw.key_takeaway,
    tldr: raw.tldr,
    imageUrl: raw.image_url,
    tags: raw.tags ?? [],
    sectors: raw.sector ?? [],
    targetGroups: raw.target_group ?? [],
    geography: raw.geography,
    createdAt: raw.created_at,
    usefulCount: state.usefulCounts.get(raw.id) ?? 0,
    commentCount: raw.comments?.[0]?.count ?? 0,
    viewerPinned: state.pinnedIds.has(raw.id),
    viewerMarkedUseful: state.usefulIds.has(raw.id),
    organization,
  };
}

/**
 * Per-post numbers that aren't columns on `posts`: "useful" counts (from the
 * post_feedback_summary view) and the viewer's own pins and ratings.
 */
async function getViewerState(postIds: string[]): Promise<ViewerState> {
  const state: ViewerState = {
    usefulCounts: new Map(),
    pinnedIds: new Set(),
    usefulIds: new Set(),
  };
  if (postIds.length === 0) return state;

  const supabase = await createClient();
  const { data: claimsData } = await supabase.auth.getClaims();
  const userId = claimsData?.claims?.sub ?? null;

  const [summary, pins, feedback] = await Promise.all([
    supabase
      .from("post_feedback_summary")
      .select("post_id, useful_count")
      .in("post_id", postIds),
    userId
      ? supabase.from("pins").select("post_id").eq("user_id", userId).in("post_id", postIds)
      : null,
    userId
      ? supabase
          .from("post_feedback")
          .select("post_id")
          .eq("user_id", userId)
          .eq("value", "useful")
          .in("post_id", postIds)
      : null,
  ]);

  if (summary.error) console.error("getViewerState summary:", summary.error);
  for (const row of summary.data ?? []) {
    if (row.post_id) state.usefulCounts.set(row.post_id, Number(row.useful_count ?? 0));
  }
  if (pins?.error) console.error("getViewerState pins:", pins.error);
  for (const row of pins?.data ?? []) state.pinnedIds.add(row.post_id);
  if (feedback?.error) console.error("getViewerState feedback:", feedback.error);
  for (const row of feedback?.data ?? []) state.usefulIds.add(row.post_id);

  return state;
}

/**
 * Every post the viewer may see, newest first. With `organizationId`, only
 * that organization's posts that are not published anonymously.
 * Throws if the query fails.
 */
export async function getFeedPosts(organizationId?: string): Promise<InsightPost[]> {
  const supabase = await createClient();
  let query = supabase
    .from("posts")
    .select(POST_SELECT)
    .order("created_at", { ascending: false });
  if (organizationId) {
    query = query.eq("org_id", organizationId).eq("is_anonymous", false);
  }
  const { data, error } = await query;
  if (error) {
    throw new Error(`Could not load posts: ${error.message}`);
  }

  const rows = (data ?? []) as unknown as RawPost[];
  const state = await getViewerState(rows.map((row) => row.id));
  return rows.map((row) => toPost(row, state));
}

/** One post, or null if it doesn't exist or the viewer may not see it. */
export async function getPostById(id: string): Promise<InsightPost | null> {
  const supabase = await createClient();
  const { data, error } = await supabase
    .from("posts")
    .select(POST_SELECT)
    .eq("id", id)
    .maybeSingle();
  if (error) {
    console.error("getPostById:", error);
    return null;
  }
  if (!data) return null;

  const state = await getViewerState([id]);
  return toPost(data as unknown as RawPost, state);
}

export function getTrendingTags(posts: InsightPost[]) {
  const counts = posts.flatMap((post) => post.tags).reduce<Record<string, number>>(
    (result, tag) => {
      result[tag] = (result[tag] ?? 0) + 1;
      return result;
    },
    {},
  );

  return Object.entries(counts)
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .slice(0, 8);
}
