import { Bookmark } from "lucide-react";

import { PostCard } from "@/components/posts/PostCard";
import type { InsightPost } from "@/types/insight";

/** The viewer's pinned posts. Pins are read from the `pins` table on the server. */
export function PinnedFeed({ posts }: { posts: InsightPost[] }) {
  const pinnedPosts = posts.filter((post) => post.viewerPinned);
  if (!pinnedPosts.length) {
    return (
      <div className="quiet-state">
        <Bookmark size={28} />
        <h2>No pinned insights yet</h2>
        <p>Use the Save action on any insight in the feed to keep it close here.</p>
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
