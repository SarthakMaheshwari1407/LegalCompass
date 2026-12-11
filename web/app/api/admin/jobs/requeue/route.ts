import { NextResponse } from "next/server";
import { z } from "zod";

import { parseJson } from "@/lib/api/parse";
import { databaseError, forbidden, getViewer } from "@/lib/auth/session";
import { createClient } from "@/lib/supabase/server";

const schema = z.object({
  job_id: z.number().int().positive("A valid job id is required."),
});

/**
 * Put a dead ingestion job back in the queue (the dead-letter queue's
 * "Requeue" button): status queued, attempts 0, due now, lease cleared, and
 * who/when recorded on the job.
 *
 * Clients can't write ingestion_jobs, so this calls requeue_ingestion_job(),
 * which re-checks that the caller is an admin inside the database.
 */
export async function POST(request: Request) {
  const viewer = await getViewer();
  if (!viewer?.isAdmin) {
    return forbidden("Admin privilege is required to requeue jobs.");
  }

  const parsed = await parseJson(request, schema);
  if (!parsed.ok) return parsed.response;

  const supabase = await createClient();
  const { data: requeued, error } = await supabase.rpc("requeue_ingestion_job", {
    p_job_id: parsed.data.job_id,
  });
  if (error) return databaseError("admin requeue", error);
  if (!requeued) {
    return NextResponse.json(
      { error: "Only dead jobs can be requeued, and not ones rejected in review." },
      { status: 409 },
    );
  }

  return NextResponse.json({ ok: true });
}
