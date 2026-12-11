import { NextResponse } from "next/server";

import { databaseError, getViewer, unauthorized } from "@/lib/auth/session";
import { createClient } from "@/lib/supabase/server";
import { postSubmissionSchema } from "@/lib/validation/post";

/**
 * Submit a new insight for moderation. RLS (posts_insert_org) only accepts it
 * when the caller is a verified organization inserting its own post as
 * draft/pending — so the org is always the real signed-in account.
 */
export async function POST(request: Request) {
  const viewer = await getViewer();
  if (!viewer) return unauthorized();

  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: "Request body must be valid JSON." }, { status: 400 });
  }

  const parsed = postSubmissionSchema.safeParse(body);
  if (!parsed.success) {
    return NextResponse.json(
      { error: "Invalid submission.", issues: parsed.error.flatten().fieldErrors },
      { status: 422 },
    );
  }

  const supabase = await createClient();
  const { data, error } = await supabase
    .from("posts")
    .insert({
      ...parsed.data,
      image_url: parsed.data.image_url ?? null,
      org_id: viewer.userId,
      status: "pending",
    })
    .select("id,title,status")
    .single();

  if (error) {
    if (error.code === "42501") {
      return NextResponse.json(
        { error: "Only verified organizations can submit insights." },
        { status: 403 },
      );
    }
    return databaseError("posts POST", error);
  }
  return NextResponse.json(data, { status: 201 });
}
