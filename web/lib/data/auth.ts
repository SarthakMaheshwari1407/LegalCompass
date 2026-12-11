import { cookies } from "next/headers";
import type { UserRole } from "@/lib/auth/roles";
import { createClient, hasSupabasePublicEnv } from "@/lib/supabase/server";

export async function getCurrentRole(): Promise<UserRole | null> {
  try {
    const cookieStore = await cookies();
    const demoCookie = cookieStore.get("otr_session")?.value;
    if (demoCookie) {
      try {
        const parsed = JSON.parse(demoCookie);
        if (parsed?.role) return parsed.role as UserRole;
      } catch {
        // Ignore JSON parse error
      }
    }

    if (!hasSupabasePublicEnv()) return null;

    const supabase = await createClient();
    const { data: claimsData } = await supabase.auth.getClaims();
    const userId = claimsData?.claims?.sub;
    if (!userId) return null;

    const { data } = await supabase
      .from("profiles")
      .select("role")
      .eq("id", userId)
      .maybeSingle();

    return (data?.role as UserRole | undefined) ?? null;
  } catch {
    return null;
  }
}
