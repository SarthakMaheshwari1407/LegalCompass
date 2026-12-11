import {
  BadgeCheck,
  Building2,
  CircleUserRound,
  FileCheck2,
  LogOut,
  ShieldCheck,
  Sparkles,
  UserCheck,
} from "lucide-react";
import Link from "next/link";
import { cookies } from "next/headers";

import { SectionShell } from "@/components/layout/SectionShell";
import { Button } from "@/components/ui/Button";
import { getViewer } from "@/lib/auth/session";
import { StoreAPI } from "@/lib/data/store";

export default async function ProfilePage() {
  const viewer = await getViewer();
  const cookieStore = await cookies();
  const demoCookie = cookieStore.get("otr_session")?.value;

  let sessionName = "Community Reader";
  let sessionEmail = "reader@seed.outlawedotr.local";
  let sessionRole = viewer?.role ?? "individual";
  let isVerified = true;

  if (demoCookie) {
    try {
      const parsed = JSON.parse(demoCookie);
      if (parsed.email) sessionEmail = parsed.email;
      if (parsed.name) sessionName = parsed.name;
      if (parsed.role) sessionRole = parsed.role;
      if (parsed.verified !== undefined) isVerified = Boolean(parsed.verified);
    } catch {
      // Ignore
    }
  }

  const pinnedCount = StoreAPI.getPinnedPostIds(viewer?.userId).length;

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
                {isVerified ? (
                  <span className="profile-verified-tag">
                    <BadgeCheck size={14} /> Verified Account
                  </span>
                ) : (
                  <span className="profile-unverified-tag">Pending Verification</span>
                )}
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
                Switch to Organization (KSLSA) →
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
