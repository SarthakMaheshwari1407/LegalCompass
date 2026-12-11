import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { SectionShell } from "@/components/layout/SectionShell";
import { PostCard } from "@/components/posts/PostCard";
import { Badge } from "@/components/ui/Badge";
import { getFeedPosts } from "@/lib/data/posts";
import { createClient } from "@/lib/supabase/server";

type PageProps = { params: Promise<{ id: string }> };

async function getOrganization(id: string) {
  const supabase = await createClient();
  const { data, error } = await supabase
    .from("organizations")
    .select("id, org_name, description, website, sectors, verified")
    .eq("id", id)
    .maybeSingle();
  if (error) console.error("OrganizationPage:", error);
  return data;
}

export async function generateMetadata({ params }: PageProps): Promise<Metadata> {
  const { id } = await params;
  const organization = await getOrganization(id);
  return { title: organization?.org_name ?? "Organization" };
}

export default async function OrganizationPage({ params }: PageProps) {
  const { id } = await params;
  const organization = await getOrganization(id);
  if (!organization) notFound();

  // RLS decides which of the organization's posts this viewer may see;
  // anonymously published posts are never listed under the organization.
  const posts = await getFeedPosts(id);

  return (
    <SectionShell
      eyebrow={organization.verified ? "Verified organization" : "Organization"}
      title={organization.org_name}
      description={organization.description ?? "Practice insights contributed to OTR."}
    >
      <div className="org-profile-meta">
        {organization.sectors.map((sector) => (
          <Badge key={sector}>{sector}</Badge>
        ))}
        {organization.website ? (
          <a href={organization.website} rel="noreferrer noopener" target="_blank">
            {organization.website}
          </a>
        ) : null}
      </div>

      {posts.length ? (
        <div className="feed-list">
          {posts.map((post) => <PostCard post={post} key={post.id} />)}
        </div>
      ) : (
        <div className="quiet-state">
          <h2>No published insights yet</h2>
          <p>This organization has not had a submission approved so far.</p>
        </div>
      )}
    </SectionShell>
  );
}
