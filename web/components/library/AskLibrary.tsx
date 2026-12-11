"use client";

import { LifeBuoy, Loader2, Send } from "lucide-react";
import Link from "next/link";
import { type FormEvent, useState } from "react";

import { Button } from "@/components/ui/Button";
import { type Citation, fieldLabel, type LibraryEvent, readEvents } from "@/lib/library/events";

type Claim = { text: string; citations: Citation[] };
type Done = Extract<LibraryEvent, { type: "done" }>;

/**
 * Ask a question of every insight the viewer may see. Claims appear only
 * after the service has checked each citation against its source; while it
 * works, the latest status message is shown.
 */
export function AskLibrary() {
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState<string | null>(null);
  const [claims, setClaims] = useState<Claim[]>([]);
  const [helpline, setHelpline] = useState<string | null>(null);
  const [done, setDone] = useState<Done | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function ask(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (question.trim().length < 5 || busy) return;
    setBusy(true);
    setStatus("Sending your question…");
    setClaims([]);
    setHelpline(null);
    setDone(null);
    setError(null);

    try {
      const response = await fetch("/api/agent/library-query", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question }),
      });
      if (!response.ok || !response.body) {
        const payload = (await response.json().catch(() => ({}))) as { error?: string };
        throw new Error(payload.error ?? "The library could not be searched right now.");
      }
      await readEvents(response.body, (item) => {
        if (item.type === "status") setStatus(item.message);
        else if (item.type === "claim") setClaims((current) => [...current, item]);
        else if (item.type === "helpline") setHelpline(item.message);
        else if (item.type === "error") setError(item.message);
        else if (item.type === "done") setDone(item);
      });
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "The library could not be searched right now.");
    } finally {
      setBusy(false);
      setStatus(null);
    }
  }

  // Number sources in order of first citation, for [1], [2] markers.
  const sourceNumbers = new Map<string, number>();
  for (const claim of claims) {
    for (const citation of claim.citations) {
      if (!sourceNumbers.has(citation.post_id)) sourceNumbers.set(citation.post_id, sourceNumbers.size + 1);
    }
  }

  return (
    <div className="ask-library">
      <form className="ask-form" onSubmit={ask}>
        <label htmlFor="library-question">Your question</label>
        <textarea
          id="library-question"
          value={question}
          onChange={(event) => setQuestion(event.target.value)}
          rows={3}
          maxLength={2000}
          placeholder="e.g. How have organisations helped widows whose pensions stopped?"
        />
        <Button type="submit" disabled={busy || question.trim().length < 5}>
          {busy ? <Loader2 size={15} className="spin" aria-hidden="true" /> : <Send size={15} aria-hidden="true" />}
          {busy ? "Working…" : "Ask the library"}
        </Button>
      </form>

      <div aria-live="polite">
        {status ? <p className="ask-status">{status}</p> : null}

        {helpline ? (
          <div className="ask-helpline" role="alert">
            <LifeBuoy size={18} aria-hidden="true" />
            <p>{helpline}</p>
          </div>
        ) : null}

        {claims.length ? (
          <section className="ask-answer">
            {claims.map((claim, index) => (
              <p key={index}>
                {claim.text}{" "}
                {claim.citations.map((citation) => (
                  <Link
                    key={`${citation.post_id}:${citation.field}`}
                    href={`/posts/${citation.post_id}`}
                    className="ask-cite"
                    title={`${citation.title}: ${fieldLabel(citation.field)}`}
                  >
                    [{sourceNumbers.get(citation.post_id)}]
                  </Link>
                ))}
              </p>
            ))}
          </section>
        ) : null}

        {done?.kind === "no_answer" ? <p className="ask-empty">{done.message}</p> : null}

        {done && done.sources.length ? (
          <ol className="ask-sources">
            {done.sources.map((source) => (
              <li key={source.post_id} value={sourceNumbers.get(source.post_id)}>
                <Link href={`/posts/${source.post_id}`}>{source.title}</Link>
              </li>
            ))}
          </ol>
        ) : null}

        {done && done.removed > 0 ? (
          <p className="ask-note">
            {done.removed} statement{done.removed === 1 ? " was" : "s were"} left out because the
            cited insights didn&apos;t support {done.removed === 1 ? "it" : "them"}.
          </p>
        ) : null}

        {done ? <p className="ask-note">{done.notice}</p> : null}
        {error ? <p className="form-error" role="alert">{error}</p> : null}
      </div>
    </div>
  );
}
