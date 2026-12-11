import { NextResponse } from "next/server";
import { z } from "zod";
import { forbidden, getViewer } from "@/lib/auth/session";
import { createClient, hasSupabasePublicEnv } from "@/lib/supabase/server";
import { StoreAPI } from "@/lib/data/store";

const schema = z.object({
  id: z.string().min(1),
});

export async function POST(request: Request) {
  const viewer = await getViewer();
  if (!viewer || !viewer.isAdmin) {
    return forbidden("Admin privilege is required to review ingestion items.");
  }

  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: "Invalid JSON body." }, { status: 400 });
  }

  const parsed = schema.safeParse(body);
  if (!parsed.success) {
    return NextResponse.json({ error: "Submission ID is required." }, { status: 422 });
  }

  const { id } = parsed.data;
  StoreAPI.clearIngestion(id);

  if (hasSupabasePublicEnv()) {
    try {
      const supabase = await createClient();
      await supabase.from("raw_submissions").update({ redaction_status: "cleared" }).eq("id", id);
    } catch (err) {
      console.error("Supabase ingestion clearance fallback:", err);
    }
  }

  return NextResponse.json({ ok: true, cleared: true });
}
