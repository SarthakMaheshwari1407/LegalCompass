import { describe, expect, it } from "vitest";

import { fieldLabel, type LibraryEvent, readEvents } from "@/lib/library/events";

function streamOf(chunks: string[]): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder();
  return new ReadableStream({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
      controller.close();
    },
  });
}

async function collect(chunks: string[]): Promise<LibraryEvent[]> {
  const events: LibraryEvent[] = [];
  await readEvents(streamOf(chunks), (event) => events.push(event));
  return events;
}

describe("readEvents", () => {
  it("reads one event per line", async () => {
    const events = await collect([
      '{"type":"status","message":"Searching"}\n{"type":"status","message":"Writing"}\n',
    ]);

    expect(events.map((e) => (e.type === "status" ? e.message : e.type))).toEqual(["Searching", "Writing"]);
  });

  it("reassembles an event split across network chunks", async () => {
    const events = await collect(['{"type":"claim","text":"Camps ', 'worked.","citations":[]}\n']);

    expect(events).toEqual([{ type: "claim", text: "Camps worked.", citations: [] }]);
  });

  it("reads a final event without a trailing newline", async () => {
    const events = await collect(['{"type":"error","message":"stopped"}']);

    expect(events).toEqual([{ type: "error", message: "stopped" }]);
  });

  it("reassembles multi-byte characters split across chunks", async () => {
    const bytes = new TextEncoder().encode('{"type":"status","message":"ಕನ್ನಡ…"}\n');
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(bytes.slice(0, 31)); // ends in the middle of a character
        controller.enqueue(bytes.slice(31));
        controller.close();
      },
    });
    const events: LibraryEvent[] = [];

    await readEvents(stream, (event) => events.push(event));

    expect(events).toEqual([{ type: "status", message: "ಕನ್ನಡ…" }]);
  });
});

describe("fieldLabel", () => {
  it("reads naturally", () => {
    expect(fieldLabel("evidence_outcome")).toBe("evidence & outcome");
    expect(fieldLabel("what_worked")).toBe("what worked");
  });
});
