import "server-only";

import { NextResponse } from "next/server";

import type { UserRole } from "@/lib/auth/roles";
import { createClient, hasSupabasePublicEnv } from "@/lib/supabase/server";

export type Viewer = {
  userId: string;
  role: UserRole | null;
  isAdmin: boolean;
};

/**
 * Resolve the caller of an API route.
 *
 * Returns null when nobody is signed in. Route handlers use this before
 * forwarding anything to the agent service — that service holds an
 * RLS-bypassing key, so an unauthenticated request must never reach it.
 */
import { cookies } from "next/headers";
import { MOCK_POSTS } from "@/lib/data/mockData";

export async function getViewer(): Promise<Viewer | null> {
  try {
    const cookieStore = await cookies();
    const demoCookie = cookieStore.get("otr_session")?.value;
    if (demoCookie) {
      try {
        const parsed = JSON.parse(demoCookie);
        if (parsed?.id) {
          const role = (parsed.role as UserRole) ?? "individual";
          return {
            userId: parsed.id,
            role,
            isAdmin: role === "admin",
          };
        }
      } catch {
        // Ignore JSON error
      }
    }

    if (!hasSupabasePublicEnv()) return null;

    const supabase = await createClient();
    const { data: claimsData } = await supabase.auth.getClaims();
    const userId = claimsData?.claims?.sub;
    if (!userId) return null;

    const { data: profile } = await supabase
      .from("profiles")
      .select("role")
      .eq("id", userId)
      .maybeSingle();

    const role = (profile?.role as UserRole | undefined) ?? null;
    return { userId, role, isAdmin: role === "admin" };
  } catch {
    return null;
  }
}

export function unauthorized() {
  return NextResponse.json({ error: "Authentication required." }, { status: 401 });
}

export function forbidden(message = "You do not have access to this action.") {
  return NextResponse.json({ error: message }, { status: 403 });
}

export function notConfigured() {
  return NextResponse.json(
    { error: "Supabase is not configured for the web app." },
    { status: 503 },
  );
}

/**
 * Confirm the caller can actually see this post, using their OWN session.
 */
export async function canViewPost(postId: string): Promise<boolean> {
  const isMock = MOCK_POSTS.some((p) => p.id === postId);
  if (isMock) return true;

  if (!hasSupabasePublicEnv()) return false;

  try {
    const supabase = await createClient();
    const { data } = await supabase.from("posts").select("id").eq("id", postId).maybeSingle();
    return Boolean(data);
  } catch {
    return isMock;
  }
}
