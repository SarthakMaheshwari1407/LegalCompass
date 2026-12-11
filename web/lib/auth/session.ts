import "server-only";

import { NextResponse } from "next/server";

import type { UserRole } from "@/lib/auth/roles";
import { createClient } from "@/lib/supabase/server";

export type Viewer = {
  userId: string;
  role: UserRole | null;
  isAdmin: boolean;
};

/**
 * Resolve the caller of an API route from their Supabase session.
 *
 * Returns null when nobody is signed in. The identity always comes from the
 * session cookie that Supabase signs — never from a cookie or body field the
 * browser could write itself.
 */
export async function getViewer(): Promise<Viewer | null> {
  try {
    const supabase = await createClient();
    const { data: claimsData } = await supabase.auth.getClaims();
    const userId = claimsData?.claims?.sub;
    if (!userId) return null;

    const { data: profile, error } = await supabase
      .from("profiles")
      .select("role")
      .eq("id", userId)
      .maybeSingle();
    if (error) {
      console.error("getViewer: could not load profile", error);
    }

    const role = (profile?.role as UserRole | undefined) ?? null;
    return { userId, role, isAdmin: role === "admin" };
  } catch (err) {
    console.error("getViewer: could not read the session", err);
    return null;
  }
}

export function unauthorized() {
  return NextResponse.json({ error: "Authentication required." }, { status: 401 });
}

export function forbidden(message = "You do not have access to this action.") {
  return NextResponse.json({ error: message }, { status: 403 });
}

/**
 * Log a failed Supabase call and return a generic 500.
 * supabase-js does not throw on RLS or SQL errors — it returns `{ error }` —
 * so every write must check that value and call this instead of reporting
 * success.
 */
export function databaseError(context: string, error: unknown) {
  console.error(`${context}:`, error);
  return NextResponse.json(
    { error: "The database rejected this request." },
    { status: 500 },
  );
}

/**
 * Confirm the caller can see this post, using their OWN session so that the
 * posts RLS policies decide.
 */
export async function canViewPost(postId: string): Promise<boolean> {
  try {
    const supabase = await createClient();
    const { data, error } = await supabase
      .from("posts")
      .select("id")
      .eq("id", postId)
      .maybeSingle();
    if (error) {
      console.error("canViewPost:", error);
      return false;
    }
    return Boolean(data);
  } catch (err) {
    console.error("canViewPost:", err);
    return false;
  }
}
