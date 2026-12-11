import type { UserRole } from "@/lib/auth/roles";
import { createClient } from "@/lib/supabase/server";

export async function getCurrentRole(): Promise<UserRole | null> {
  try {
    const supabase = await createClient();
    const { data: claimsData } = await supabase.auth.getClaims();
    const userId = claimsData?.claims?.sub;
    if (!userId) return null;

    const { data, error } = await supabase
      .from("profiles")
      .select("role")
      .eq("id", userId)
      .maybeSingle();
    if (error) {
      console.error("getCurrentRole:", error);
      return null;
    }

    return (data?.role as UserRole | undefined) ?? null;
  } catch (err) {
    console.error("getCurrentRole:", err);
    return null;
  }
}
