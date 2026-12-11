import type { Metadata } from "next";

import { SectionShell } from "@/components/layout/SectionShell";
import { AskLibrary } from "@/components/library/AskLibrary";

export const metadata: Metadata = { title: "Ask the library" };

export default function AskPage() {
  return (
    <SectionShell
      eyebrow="Knowledge discovery"
      title="Ask the library"
      description="Ask a question and get an answer drawn only from published insights you can see. Every statement links to the insight it comes from, and statements the sources don't support are left out."
    >
      <AskLibrary />
    </SectionShell>
  );
}
