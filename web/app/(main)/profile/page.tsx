import {
  BadgeCheck,
  Building2,
  CircleUserRound,
  LogOut,
  ShieldCheck,
  Sparkles,
  UserCheck,
} from "lucide-react";
import Link from "next/link";

import { SectionShell } from "@/components/layout/SectionShell";
import { Button } from "@/components/ui/Button";
import { getViewer } from "@/lib/auth/session";
import { createClient } from "@/lib/supabase/server";

export default async function ProfilePage() {
  // The proxy requires a session for this page.
  const viewer = await getViewer();
  const supabase = await createClient();
  const { data: claimsData } = await supabase.auth.getClaims();
  const userId = viewer?.userId ?? "";

  const [profile, organization, pins] = await Promise.all([
    supabase.from("profiles").select("display_name").eq("id", userId).maybeSingle(),
    supabase.from("organizations").select("verified").eq("id", userId).maybeSingle(),
    supabase.from("pins").select("post_id", { count: "exact", head: true }).eq("user_id", userId),
  ]);
  for (const result of [profile, organization, pins]) {
    if (result.error) console.error("ProfilePage:", result.error);
  }

  const sessionName = profile.data?.display_name ?? "Member";
  const sessionEmail = (claimsData?.claims?.email as string | undefined) ?? "";
  const sessionRole = viewer?.role ?? "individual";
  // Only organizations go through verification; null = not applicable.
  const isVerified = sessionRole === "org" ? Boolean(organization.data?.verified) : null;
  const pinnedCount = pins.count ?? 0;

  return (
    <SectionShell
      eyebrow="Member workspace"
      title="Your OTR account"
      description="Manage active role credentials, switch between test accounts, and review saved practice insights."
    >
      <div className="profile-container">
        <section className="profile-card">
          <div className="profile-card-header">
            <div className="profile-avatar">
              <CircleUserRound size={36} />
            </div>
            <div>
              <h2>{sessionName}</h2>
              <p className="profile-email">{sessionEmail}</p>
              <div className="profile-badges">
                <span className={`status-label status-${sessionRole === "admin" ? "approved" : sessionRole === "org" ? "verified" : "pending"}`}>
                  {sessionRole === "admin" ? "Platform Administrator" : sessionRole === "org" ? "Verified Organization" : "Reader / Member"}
                </span>
                {isVerified === true ? (
                  <span className="profile-verified-tag">
                    <BadgeCheck size={14} /> Verified Account
                  </span>
                ) : isVerified === false ? (
                  <span className="profile-unverified-tag">Pending Verification</span>
                ) : null}
              </div>
            </div>
          </div>

          <div className="profile-stats-grid">
            <div className="profile-stat-box">
              <strong>{pinnedCount}</strong>
              <span>Pinned Insights</span>
              <Link href="/pinned">View library →</Link>
            </div>
            <div className="profile-stat-box">
              <strong>{sessionRole === "admin" ? "Admin" : sessionRole === "org" ? "Publisher" : "Read-Only"}</strong>
              <span>Permission Level</span>
              <small>{sessionRole === "admin" ? "All controls active" : sessionRole === "org" ? "Submit & upload enabled" : "Read & pin enabled"}</small>
            </div>
          </div>

          <div className="profile-logout-wrap">
            <form action="/api/auth/logout" method="post">
              <Button type="submit" variant="ghost">
                <LogOut size={16} /> Sign out of current session
              </Button>
            </form>
          </div>
        </section>

        <section className="profile-switcher-section">
          <div className="profile-switcher-heading">
            <Sparkles size={18} />
            <div>
              <h3>1-Click Role Switcher</h3>
              <p>Quickly switch between all three platform roles to test different views and permissions.</p>
            </div>
          </div>

          <div className="profile-role-cards">
            <div className={`role-card ${sessionRole === "individual" ? "role-card-active" : ""}`}>
              <div className="role-card-top">
                <UserCheck size={20} />
                <strong>1. Reader Access</strong>
              </div>
              <p>Browse insights, test RAG AI chatbot, translate to Kannada, bookmark cases.</p>
              <Link href="/login" className="button button-secondary button-sm">
                Switch to Reader Account →
              </Link>
            </div>

            <div className={`role-card ${sessionRole === "org" ? "role-card-active" : ""}`}>
              <div className="role-card-top">
                <Building2 size={20} />
                <strong>2. Organization Workspace</strong>
              </div>
              <p>Submit insights, upload raw case files for PII redaction, join discussions.</p>
              <Link href="/organization-login" className="button button-secondary button-sm">
                Switch to Organization →
              </Link>
            </div>

            <div className={`role-card ${sessionRole === "admin" ? "role-card-active" : ""}`}>
              <div className="role-card-top">
                <ShieldCheck size={20} />
                <strong>3. OutLawed Admin Portal</strong>
              </div>
              <p>Review moderation queue, confirm PII redactions, verify organizations, view knowledge gaps.</p>
              <Link href="/admin-login" className="button button-secondary button-sm">
                Switch to Admin Portal →
              </Link>
            </div>
          </div>
        </section>
      </div>
    </SectionShell>
  );
}
