import { NextResponse } from "next/server";
import { z } from "zod";

import { databaseError, getViewer, unauthorized } from "@/lib/auth/session";
import { loadSubmissionStatus } from "@/lib/submissions/status";
import { createClient } from "@/lib/supabase/server";

type RouteContext = { params: Promise<{ id: string }> };

const NOT_FOUND = { error: "That submission does not exist." };

/**
 * Where an upload is in the pipeline (stage, status, attempts, last_error,
 * and the phase shown in the step indicator). The submission page polls it.
 *
 * Only the owning organization or an admin gets an answer (RLS on the
 * views); anyone else gets the same 404 as for an id that doesn't exist.
 */
export async function GET(_request: Request, { params }: RouteContext) {
  const viewer = await getViewer();
  if (!viewer) return unauthorized();

  const { id } = await params;
  if (!z.string().uuid().safeParse(id).success) {
    return NextResponse.json(NOT_FOUND, { status: 404 });
  }

  const result = await loadSubmissionStatus(await createClient(), id, viewer);
  if (!result.ok) return databaseError("submissions/[id]/status", result.error);
  if (!result.status) return NextResponse.json(NOT_FOUND, { status: 404 });
  return NextResponse.json(result.status);
}
