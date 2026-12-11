import { NextResponse } from "next/server";

import { createClient } from "@/lib/supabase/server";

export async function POST(request: Request) {
  try {
    const supabase = await createClient();
    const { error } = await supabase.auth.signOut();
    if (error) console.error("Logout error:", error);
  } catch (error) {
    console.error("Logout error:", error);
  }

  return NextResponse.redirect(new URL("/login", request.url), 303);
}
