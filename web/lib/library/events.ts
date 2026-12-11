/** Events streamed by POST /api/agent/library-query (one JSON object per line). */
export type Citation = { post_id: string; field: string; title: string };

export type LibraryEvent =
  | { type: "status"; message: string }
  | { type: "claim"; text: string; citations: Citation[] }
  | { type: "helpline"; message: string }
  | { type: "error"; message: string }
  | {
      type: "done";
      kind: "answer" | "no_answer" | "helpline";
      message?: string;
      removed: number;
      sources: { post_id: string; title: string }[];
      retrieval_mode: string | null;
      notice: string;
    };

/**
 * Split a byte stream into NDJSON events as they arrive.
 *
 * Network chunks don't respect line boundaries: one chunk can end halfway
 * through an event, so the unfinished tail is kept until the next chunk
 * completes it.
 */
export async function readEvents(
  stream: ReadableStream<Uint8Array>,
  onEvent: (event: LibraryEvent) => void,
): Promise<void> {
  const reader = stream.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  const flush = (final: boolean) => {
    const lines = buffer.split("\n");
    buffer = final ? "" : (lines.pop() ?? "");
    for (const line of lines) {
      if (line.trim()) onEvent(JSON.parse(line) as LibraryEvent);
    }
  };

  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    flush(false);
  }
  buffer += decoder.decode();
  flush(true);
}

/** Human label for a cited field: "evidence_outcome" -> "evidence & outcome". */
export function fieldLabel(field: string): string {
  return field === "evidence_outcome" ? "evidence & outcome" : field.replace(/_/g, " ");
}
