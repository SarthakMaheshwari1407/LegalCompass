"use client";

import {
  Bot,
  ChevronDown,
  CornerDownLeft,
  Maximize2,
  Minimize2,
  MessageSquare,
  Sparkles,
  X,
} from "lucide-react";
import Link from "next/link";
import { type FormEvent, useRef, useState } from "react";

import { Button } from "@/components/ui/Button";

type Message = { role: "user" | "assistant"; content: string };

const SUGGESTIONS = [
  "What are the main workload challenges for PLVs?",
  "How did Kannada training reduce fear of police?",
  "What protocols worked for cybercrime legal aid?",
  "Why is DLSA honorarium tracking critical?",
];

export function AIChatModal() {
  const [open, setOpen] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [messages, setMessages] = useState<Message[]>([
    {
      role: "assistant",
      content:
        "Hello! I am the **OutLawed AI Practice Assistant**. I can help you explore legal-aid lessons, field protocols across Karnataka districts, DLSA coordination models, and frontline volunteer practices. What would you like to know?",
    },
  ]);
  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const transcriptRef = useRef<HTMLDivElement>(null);

  async function sendMessage(rawText: string) {
    const text = rawText.trim();
    if (!text || streaming) return;

    setError(null);
    setInput("");
    setMessages((prev) => [
      ...prev,
      { role: "user", content: text },
      { role: "assistant", content: "" },
    ]);
    setStreaming(true);

    try {
      const response = await fetch("/api/agent/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: text }),
      });

      if (!response.ok || !response.body) {
        throw new Error("The AI assistant could not respond.");
      }

      const reader = response.body.getReader();
      const decoder = new TextDecoder();

      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        const chunk = decoder.decode(value, { stream: true });
        setMessages((prev) => {
          const next = [...prev];
          const lastIdx = next.length - 1;
          next[lastIdx] = {
            role: "assistant",
            content: next[lastIdx].content + chunk,
          };
          return next;
        });
        transcriptRef.current?.scrollTo({ top: transcriptRef.current.scrollHeight });
      }
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "An error occurred.");
    } finally {
      setStreaming(false);
    }
  }

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    void sendMessage(input);
  }

  function renderContentWithLinks(content: string) {
    // Convert markdown bold and markdown links to React elements
    const parts = content.split(/(\[.*?\]\(.*?\))/g);
    return parts.map((part, idx) => {
      const linkMatch = part.match(/^\[(.*?)\]\((.*?)\)$/);
      if (linkMatch) {
        const [, linkText, linkHref] = linkMatch;
        return (
          <Link
            key={idx}
            href={linkHref}
            className="ai-chat-link"
            onClick={() => setOpen(false)}
          >
            {linkText}
          </Link>
        );
      }
      return <span key={idx} dangerouslySetInnerHTML={{ __html: part.replace(/\*\*(.*?)\*\*/g, '<strong>$1</strong>').replace(/\n/g, '<br/>') }} />;
    });
  }

  if (!open) {
    return (
      <button
        type="button"
        className="ai-chat-floating-trigger"
        onClick={() => setOpen(true)}
        aria-label="Open OutLawed AI Assistant"
      >
        <Sparkles size={18} className="ai-sparkle-icon" />
        <span>Ask OutLawed AI</span>
      </button>
    );
  }

  return (
    <div className={`ai-chat-modal-overlay ${expanded ? "ai-chat-modal-expanded" : ""}`}>
      <div className="ai-chat-modal-container">
        <header className="ai-chat-modal-header">
          <div className="ai-chat-header-left">
            <Bot size={20} className="ai-chat-bot-icon" />
            <div>
              <h3>OutLawed AI Assistant</h3>
              <p>Grounded on verified OTR legal-aid evidence</p>
            </div>
          </div>
          <div className="ai-chat-header-actions">
            <button
              type="button"
              className="ai-chat-icon-btn"
              onClick={() => setExpanded(!expanded)}
              aria-label={expanded ? "Restore size" : "Expand chat"}
            >
              {expanded ? <Minimize2 size={16} /> : <Maximize2 size={16} />}
            </button>
            <button
              type="button"
              className="ai-chat-icon-btn"
              onClick={() => setOpen(false)}
              aria-label="Close assistant"
            >
              <X size={18} />
            </button>
          </div>
        </header>

        <div className="ai-chat-modal-body" ref={transcriptRef}>
          {messages.map((msg, i) => (
            <div key={i} className={`ai-chat-bubble ai-chat-bubble-${msg.role}`}>
              {msg.role === "assistant" && <Bot size={16} className="ai-avatar-mini" />}
              <div className="ai-chat-bubble-text">
                {msg.content ? (
                  renderContentWithLinks(msg.content)
                ) : (
                  <span className="rag-typing">
                    <i /><i /><i />
                  </span>
                )}
              </div>
            </div>
          ))}
          {error && <p className="form-error ai-chat-error">{error}</p>}
        </div>

        {messages.length === 1 && (
          <div className="ai-chat-suggestions-tray">
            <span>Suggested questions:</span>
            <div className="ai-chat-pill-list">
              {SUGGESTIONS.map((s, idx) => (
                <button
                  key={idx}
                  type="button"
                  className="ai-chat-pill"
                  onClick={() => void sendMessage(s)}
                >
                  {s}
                </button>
              ))}
            </div>
          </div>
        )}

        <form className="ai-chat-modal-footer" onSubmit={handleSubmit}>
          <input
            className="input ai-chat-input"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="Ask about frontline protocols, DLSA models, PLV challenges…"
            disabled={streaming}
            maxLength={1000}
          />
          <Button type="submit" disabled={streaming || !input.trim()}>
            <CornerDownLeft size={16} />
          </Button>
        </form>
      </div>
    </div>
  );
}
