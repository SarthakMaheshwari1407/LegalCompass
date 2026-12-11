"use client";

import { Bookmark } from "lucide-react";
import { useEffect, useState } from "react";

import { PostCard } from "@/components/posts/PostCard";
import type { InsightPost } from "@/types/insight";

function loadLocalPinnedIds(): Set<string> {
  const ids = new Set<string>();
  try {
    const list = JSON.parse(localStorage.getItem("otr:pinned-posts") ?? "[]") as string[];
    list.forEach((id) => ids.add(id));

    // Also check individual keys
    for (let i = 0; i < localStorage.length; i++) {
      const key = localStorage.key(i);
      if (key?.startsWith("otr-saved:") && localStorage.getItem(key) === "true") {
        ids.add(key.replace("otr-saved:", ""));
      }
    }
  } catch {
    // Ignore
  }
  return ids;
}

export function PinnedFeed({ posts }: { posts: InsightPost[] }) {
  const [pinnedIds, setPinnedIds] = useState<Set<string>>(() => loadLocalPinnedIds());

  useEffect(() => {
    async function fetchServerPins() {
      try {
        const res = await fetch("/api/pins");
        if (res.ok) {
          const data = (await res.json()) as { pinned_post_ids?: string[] };
          if (data.pinned_post_ids && data.pinned_post_ids.length > 0) {
            setPinnedIds((prev) => {
              const next = new Set(prev);
              data.pinned_post_ids?.forEach((id) => next.add(id));
              return next;
            });
          }
        }
      } catch {
        // Ignore
      }
    }

    const refresh = () => {
      const local = loadLocalPinnedIds();
      setPinnedIds(local);
    };

    refresh();
    void fetchServerPins();

    window.addEventListener("otr:local-state", refresh);
    window.addEventListener("otr-saved-change", refresh);
    window.addEventListener("storage", refresh);
    return () => {
      window.removeEventListener("otr:local-state", refresh);
      window.removeEventListener("otr-saved-change", refresh);
      window.removeEventListener("storage", refresh);
    };
  }, []);

  const pinnedPosts = posts.filter((post) => pinnedIds.has(post.id));
  if (!pinnedPosts.length) {
    return (
      <div className="quiet-state">
        <Bookmark size={28} />
        <h2>No pinned insights yet</h2>
        <p>Use the Pin or Save action on any insight in the feed to keep it close here.</p>
      </div>
    );
  }

  return (
    <div className="feed-list">
      {pinnedPosts.map((post) => (
        <PostCard post={post} key={post.id} />
      ))}
    </div>
  );
}
