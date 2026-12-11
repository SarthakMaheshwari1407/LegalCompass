import { NextResponse } from "next/server";

import { createClient, hasSupabasePublicEnv } from "@/lib/supabase/server";

export async function POST(request: Request) {
  if (hasSupabasePublicEnv()) {
    try {
      const supabase = await createClient();
      await supabase.auth.signOut();
    } catch (error) {
      console.error("Logout error:", error);
    }
  }

  const response = NextResponse.redirect(new URL("/login", request.url), 303);
  response.cookies.delete("otr_session");
  return response;
}

