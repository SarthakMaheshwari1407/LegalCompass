import { NextResponse } from "next/server";
import { z } from "zod";
import { createClient, hasSupabasePublicEnv } from "@/lib/supabase/server";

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
  const userRole = isOrg ? "org" : "individual";

  if (!hasSupabasePublicEnv()) {
    const userId = "usr-" + email.toLowerCase().replace(/[^a-z0-9]/g, "-");
    const response = NextResponse.json({
      ok: true,
      demo: true,
      role: userRole,
      userId,
    });

    response.cookies.set({
      name: "otr_session",
      value: JSON.stringify({
        id: userId,
        email: email.toLowerCase(),
        name: displayName,
        role: userRole,
        verified: !isOrg, // readers are ready immediately; orgs proceed to verification
      }),
      path: "/",
      httpOnly: false,
      sameSite: "lax",
      maxAge: 60 * 60 * 24 * 7,
    });

    return response;
  }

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

    if (data.user) {
      await supabase.from("profiles").upsert({
        id: data.user.id,
        display_name: displayName,
        role: userRole,
      });
    }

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
