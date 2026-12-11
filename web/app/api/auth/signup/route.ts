import { NextResponse } from "next/server";
import { z } from "zod";
import { createClient } from "@/lib/supabase/server";

const signupSchema = z.object({
  displayName: z.string().trim().min(2).max(100),
  email: z.string().email(),
  password: z.string().min(6),
  mode: z.enum(["reader", "organization", "member"]).default("reader"),
});

export async function POST(request: Request) {
  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: "Invalid signup request." }, { status: 400 });
  }

  const parsed = signupSchema.safeParse(body);
  if (!parsed.success) {
    return NextResponse.json(
      { error: "Provide a valid name, email address, and password." },
      { status: 400 },
    );
  }

  const { displayName, email, password, mode } = parsed.data;
  const isOrg = mode === "organization";

  try {
    const supabase = await createClient();
    const { data, error } = await supabase.auth.signUp({
      email,
      password,
      options: {
        data: {
          display_name: displayName,
          account_intent: isOrg ? "organization" : "reader",
        },
      },
    });

    if (error) {
      return NextResponse.json({ error: error.message }, { status: 400 });
    }

    // The on_auth_user_created trigger creates the profile as `individual`
    // with this display name. An organization becomes `org` only when an
    // admin approves its verification request — the client never picks its
    // own role.

    return NextResponse.json({
      ok: true,
      hasSession: Boolean(data.session),
      userId: data.user?.id,
    });
  } catch (caught) {
    console.error("Signup error:", caught);
    return NextResponse.json(
      {
        error:
          caught instanceof Error
            ? caught.message
            : "An unexpected error occurred during signup.",
      },
      { status: 500 },
    );
  }
}
