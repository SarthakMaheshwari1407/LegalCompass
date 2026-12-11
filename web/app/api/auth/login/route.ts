import { NextResponse } from "next/server";
import { z } from "zod";

import { createClient, hasSupabasePublicEnv } from "@/lib/supabase/server";

const loginSchema = z.object({
  email: z.string().email(),
  password: z.string().min(1),
  mode: z.enum(["reader", "organization", "org", "admin", "member"]).default("reader"),
});

const DEMO_ACCOUNTS: Record<
  string,
  { role: "admin" | "individual" | "org"; verified?: boolean; password: string }
> = {
  "admin.outlawedindia@seed.outlawedotr.local": {
    role: "admin",
    password: "ChangeMe123!seed",
  },
  "reader@seed.outlawedotr.local": {
    role: "individual",
    password: "ChangeMe123!seed",
  },
  "kslsa@seed.outlawedotr.local": {
    role: "org",
    verified: true,
    password: "ChangeMe123!seed",
  },
  "haveri.dlsa@seed.outlawedotr.local": {
    role: "org",
    verified: true,
    password: "ChangeMe123!seed",
  },
  "chikkaballapur.dlsa@seed.outlawedotr.local": {
    role: "org",
    verified: true,
    password: "ChangeMe123!seed",
  },
  "kolar.dlsa@seed.outlawedotr.local": {
    role: "org",
    verified: true,
    password: "ChangeMe123!seed",
  },
  "ramanagara.dlsa@seed.outlawedotr.local": {
    role: "org",
    verified: false,
    password: "ChangeMe123!seed",
  },
};

export async function POST(request: Request) {
  let body: unknown;

  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: "Invalid login request." }, { status: 400 });
  }

  const parsed = loginSchema.safeParse(body);
  if (!parsed.success) {
    return NextResponse.json(
      { error: "Enter a valid email address and password." },
      { status: 400 },
    );
  }

  const mode = parsed.data.mode === "member" ? "reader" : parsed.data.mode;

  if (!hasSupabasePublicEnv()) {
    const demoUser = DEMO_ACCOUNTS[parsed.data.email.toLowerCase()];
    if (!demoUser || demoUser.password !== parsed.data.password) {
      return NextResponse.json(
        { error: "Invalid email or password." },
        { status: 401 },
      );
    }

    if (mode === "admin" && demoUser.role !== "admin") {
      return NextResponse.json(
        { error: "This account does not have OutLawed administrator access." },
        { status: 403 },
      );
    }

    if (mode === "organization") {
      if (demoUser.role !== "org" || !demoUser.verified) {
        return NextResponse.json(
          { error: "This organization has not been verified for publishing access." },
          { status: 403 },
        );
      }
    }

    if (mode === "reader" && demoUser.role !== "individual") {
      return NextResponse.json(
        {
          error:
            demoUser.role === "org"
              ? "Use the organization sign-in page for this account."
              : "Use the correct portal for this account.",
        },
        { status: 403 },
      );
    }

    const response = NextResponse.json({ ok: true, demo: true });
    response.cookies.set({
      name: "otr_session",
      value: JSON.stringify({
        id: parsed.data.email.toLowerCase().replace(/[^a-z0-9]/g, "-"),
        email: parsed.data.email.toLowerCase(),
        role: demoUser.role,
        verified: demoUser.verified ?? true,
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
    const { data, error } = await supabase.auth.signInWithPassword({
      email: parsed.data.email,
      password: parsed.data.password,
    });

    if (error || !data.user || !data.session) {
      console.error(
        "Supabase password sign-in failed:",
        error?.message ?? "No user session was returned.",
      );
      return NextResponse.json(
        { error: "Invalid email or password." },
        { status: 401 },
      );
    }

    const { data: profile } = await supabase
      .from("profiles")
      .select("role")
      .eq("id", data.user.id)
      .maybeSingle();

    if (mode === "admin" && profile?.role !== "admin") {
      await supabase.auth.signOut();
      return NextResponse.json(
        { error: "This account does not have OutLawed administrator access." },
        { status: 403 },
      );
    }

    if (mode === "organization") {
      const { data: organization } = await supabase
        .from("organizations")
        .select("verified")
        .eq("id", data.user.id)
        .maybeSingle();

      if (profile?.role !== "org" || !organization?.verified) {
        await supabase.auth.signOut();
        return NextResponse.json(
          { error: "This organization has not been verified for publishing access." },
          { status: 403 },
        );
      }
    }

    if (mode === "reader" && profile?.role !== "individual") {
      await supabase.auth.signOut();
      return NextResponse.json(
        {
          error:
            profile?.role === "org"
              ? "Use the organization sign-in page for this account."
              : "Use the correct portal for this account.",
        },
        { status: 403 },
      );
    }

    return NextResponse.json({ ok: true });
  } catch (caught) {
    console.error("Login unexpected error:", caught);
    return NextResponse.json(
      {
        error:
          caught instanceof Error
            ? caught.message
            : "An unexpected error occurred during sign in.",
      },
      { status: 500 },
    );
  }
}
