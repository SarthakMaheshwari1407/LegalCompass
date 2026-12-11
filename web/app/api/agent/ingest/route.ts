import { NextResponse } from "next/server";
import { z } from "zod";

import { guardAgentRequest } from "@/lib/api/agentGuard";
import { forbidden } from "@/lib/auth/session";
import { registerUpload } from "@/lib/submissions/registerUpload";
import { createClient } from "@/lib/supabase/server";

const MAX_BYTES = 15 * 1024 * 1024;
const ACCEPTED_EXTENSIONS = new Set([
  ".txt",
  ".md",
  ".csv",
  ".vtt",
  ".srt",
  ".docx",
  ".pdf",
  ".pptx",
]);

// `error` (not a per-check message) so a field that is missing altogether,
// which FormData reports as null, gets the same clear message.
const fieldsSchema = z.object({
  source_type: z.enum(["session_notes", "transcript", "slide_deck", "other"], {
    error: "Choose a valid source type.",
  }),
  client_request_id: z.uuid({ error: "A client_request_id (UUID) is required." }),
});

/**
 * Accept an upload for background processing.
 *
 * Returns 202 with the new submission's id; the worker then extracts,
 * redacts and structures it, and the submission page polls
 * /api/submissions/[id]/status. Sending the same client_request_id again
 * (retry, double click) returns 200 with the submission the first request
 * created: see registerUpload.
 */
export async function POST(request: Request) {
  const guard = await guardAgentRequest();
  if (!guard.ok) return guard.response;
  const { viewer } = guard;

  const supabase = await createClient();
  const { data: organization } = await supabase
    .from("organizations")
    .select("id,verified")
    .eq("id", viewer.userId)
    .maybeSingle();
  if (!organization?.verified) {
    return forbidden("A verified organization account is required to upload raw material.");
  }

  let formData: FormData;
  try {
    formData = await request.formData();
  } catch {
    return NextResponse.json(
      { error: "Send the file as multipart/form-data." },
      { status: 400 },
    );
  }

  const file = formData.get("file");
  if (!(file instanceof File)) {
    return NextResponse.json({ error: "Choose a file to upload." }, { status: 422 });
  }
  const fields = fieldsSchema.safeParse({
    source_type: formData.get("source_type"),
    client_request_id: formData.get("client_request_id"),
  });
  if (!fields.success) {
    return NextResponse.json({ error: fields.error.issues[0].message }, { status: 422 });
  }
  if (file.size === 0) {
    return NextResponse.json({ error: "The selected file is empty." }, { status: 422 });
  }
  if (file.size > MAX_BYTES) {
    return NextResponse.json(
      { error: "That file is over 15 MB. Split it and upload the parts separately." },
      { status: 413 },
    );
  }
  const dot = file.name.lastIndexOf(".");
  const extension = dot >= 0 ? file.name.slice(dot).toLowerCase() : "";
  if (!ACCEPTED_EXTENSIONS.has(extension)) {
    return NextResponse.json(
      { error: "Use a TXT, Markdown, CSV, transcript, DOCX, PDF, or PPTX file." },
      { status: 415 },
    );
  }

  const result = await registerUpload(supabase, {
    orgId: viewer.userId,
    clientRequestId: fields.data.client_request_id,
    sourceType: fields.data.source_type,
    file: { name: file.name, type: file.type, body: file },
  });
  return NextResponse.json(result.body, { status: result.status });
}
