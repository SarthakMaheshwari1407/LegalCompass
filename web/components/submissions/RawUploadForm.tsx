"use client";

import { FileUp, ShieldCheck } from "lucide-react";
import { useRouter } from "next/navigation";
import { type FormEvent, useState } from "react";

import { Button } from "@/components/ui/Button";

const SOURCE_TYPES = [
  { value: "session_notes", label: "Session notes" },
  { value: "transcript", label: "Transcript" },
  { value: "slide_deck", label: "Slide deck" },
  { value: "other", label: "Other" },
] as const;

const ACCEPTED = ".txt,.md,.csv,.vtt,.srt,.docx,.pdf,.pptx";
const MAX_BYTES = 15 * 1024 * 1024;

/**
 * Raw material upload.
 *
 * The authenticated Next.js route stores the file and registers the
 * submission; the background worker then extracts, redacts and structures it.
 * Uploading through the route (not straight from the browser to storage)
 * keeps storage/CORS failures from looking like a dead button and lets the UI
 * show the actual server-side error.
 */
export function RawUploadForm() {
  const router = useRouter();
  const [file, setFile] = useState<File | null>(null);
  // One id per chosen file, sent with every attempt to upload it. If a
  // request is retried or the button double-clicked, the server recognises
  // the id and returns the first submission instead of creating another.
  const [clientRequestId, setClientRequestId] = useState<string | null>(null);
  const [sourceType, setSourceType] = useState<(typeof SOURCE_TYPES)[number]["value"]>("session_notes");
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!file) {
      setError("Choose a file to upload.");
      return;
    }
    if (file.size > MAX_BYTES) {
      setError("That file is over 15 MB. Split it and upload the parts separately.");
      return;
    }

    setError(null);
    setUploading(true);

    try {
      const body = new FormData();
      body.set("file", file);
      body.set("source_type", sourceType);
      if (clientRequestId) body.set("client_request_id", clientRequestId);

      const response = await fetch("/api/agent/ingest", {
        method: "POST",
        body,
      });

      const payload = (await response.json()) as { submission_id?: string; error?: string };
      if (!response.ok || !payload.submission_id) {
        throw new Error(payload.error ?? "The upload could not be processed.");
      }

      // Accepted (202), or already accepted earlier (200): either way,
      // redaction runs in the background and the submission page shows
      // where it has got to.
      router.push(`/submissions/${payload.submission_id}`);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "The upload could not be processed.");
      setUploading(false);
    }
  }

  return (
    <div className="raw-upload">
      <div className="raw-upload-notice">
        <ShieldCheck size={18} aria-hidden="true" />
        <div>
          <strong>Redacted before anyone reads it</strong>
          <p>
            Your file is scanned for names, contact details, ID and case numbers
            before it reaches a reviewer. The original never leaves the secure
            service — admins only ever see the redacted version.
          </p>
        </div>
      </div>

      <form className="raw-upload-form" onSubmit={submit}>
        <label className="submission-field">
          <span>Source material<b>Required</b></span>
          <em>
            Typed documents only — .txt, .md, .csv, .vtt, .srt, .docx, .pdf, .pptx.
            Scanned pages and handwriting are not supported; paste the transcribed
            text instead.
          </em>
          <input
            type="file"
            accept={ACCEPTED}
            onChange={(event) => {
              const chosen = event.target.files?.[0] ?? null;
              setFile(chosen);
              setClientRequestId(chosen ? crypto.randomUUID() : null);
              setError(null);
            }}
          />
        </label>

        <label className="submission-field">
          <span>What is this?<b>Required</b></span>
          <select
            value={sourceType}
            onChange={(event) => setSourceType(event.target.value as typeof sourceType)}
          >
            {SOURCE_TYPES.map((type) => (
              <option key={type.value} value={type.value}>{type.label}</option>
            ))}
          </select>
        </label>

        {error ? <p className="form-error" role="alert">{error}</p> : null}

        <Button type="submit" disabled={uploading || !file}>
          <FileUp size={15} aria-hidden="true" />
          {uploading ? "Uploading securely…" : "Upload and redact"}
        </Button>

        <p className="raw-upload-progress">
          Redaction runs in the background after the upload. Longer transcripts
          are split into sections and checked separately, so it can take a few
          minutes; you can leave the page and come back.
        </p>
      </form>
    </div>
  );
}
