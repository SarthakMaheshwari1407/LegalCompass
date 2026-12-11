import { BadgeCheck, FileCheck2, Flag, Layers, ShieldAlert, Users } from "lucide-react";
import type { Metadata } from "next";

import { AdminStatCard } from "@/components/admin/AdminStatCard";
import { createClient } from "@/lib/supabase/server";

export const metadata: Metadata = { title: "Admin dashboard" };

export default async function AdminDashboardPage() {
  const supabase = await createClient();
  const exact = { count: "exact" as const, head: true };

  const results = await Promise.all([
    supabase.from("posts").select("*", exact).in("status", ["pending", "changes_requested"]),
    supabase.from("posts").select("*", exact).eq("status", "approved"),
    supabase.from("verification_requests").select("*", exact).eq("status", "pending"),
    supabase
      .from("raw_submissions")
      .select("*", exact)
      .in("redaction_status", ["needs_manual_review", "failed"]),
    supabase.from("reports").select("*", exact).eq("status", "open"),
    supabase.from("organizations").select("*", exact).eq("verified", true),
  ]);
  // AI spend this month, highest first (RLS: admins see every org).
  const { data: spendRows, error: spendError } = await supabase
    .from("org_ai_spend")
    .select("org_id, org_name, budget_usd, spent_usd, tokens, calls")
    .order("spent_usd", { ascending: false })
    .limit(10);
  if (spendError) console.error("AdminDashboardPage spend:", spendError);
  const spend = (spendRows ?? []).filter((row) => Number(row.calls) > 0);
  const overBudget = spend.filter((row) => Number(row.spent_usd) >= Number(row.budget_usd)).length;
  for (const result of results) {
    if (result.error) console.error("AdminDashboardPage count:", result.error);
  }
  const [pendingPosts, approvedPosts, pendingVerifications, ingestionFlags, openReports, orgs] =
    results.map((result) => result.count ?? 0);

  return (
    <div className="admin-page">
      <header className="admin-page-header">
        <div>
          <span className="page-eyebrow">OutLawed India operations</span>
          <h1>Dashboard</h1>
          <p>Everything waiting on an admin decision, and the shape of the library.</p>
        </div>
      </header>

      <div className="admin-stat-grid">
        <AdminStatCard
          label="Awaiting moderation"
          value={pendingPosts}
          hint="Submissions no one outside the organization can see yet."
          href="/moderation"
          icon={FileCheck2}
          tone={pendingPosts > 0 ? "attention" : "neutral"}
        />
        <AdminStatCard
          label="Redactions to confirm"
          value={ingestionFlags}
          hint="Raw uploads flagged for a human check."
          href="/ingestion-queue"
          icon={ShieldAlert}
          tone={ingestionFlags > 0 ? "attention" : "neutral"}
        />
        <AdminStatCard
          label="Verification applications"
          value={pendingVerifications}
          hint="Organizations and peer reviewers awaiting credentialing."
          href="/verifications"
          icon={BadgeCheck}
          tone={pendingVerifications > 0 ? "attention" : "neutral"}
        />
        <AdminStatCard
          label="Open reports"
          value={openReports}
          hint="Flagged posts and comments."
          href="/reports"
          icon={Flag}
          tone={openReports > 0 ? "attention" : "neutral"}
        />
        <AdminStatCard
          label="Published insights"
          value={approvedPosts}
          hint="Live and discoverable across the platform."
          href="/library"
          icon={Layers}
        />
        <AdminStatCard
          label="Verified organizations"
          value={orgs}
          hint="Accounts permitted to submit."
          icon={Users}
        />
      </div>

      <section className="admin-spend">
        <h2>
          AI spend this month{" "}
          {overBudget ? <span className="status-label status-failed">{overBudget} over budget</span> : null}
        </h2>
        <p>
          Estimated from token counts and the configured per-token prices. An organization at
          its budget gets a clear &ldquo;budget used&rdquo; error from every AI feature until next
          month or until its budget is raised.
        </p>
        {spend.length ? (
          <table className="admin-spend-table">
            <thead>
              <tr>
                <th>Organization</th>
                <th>Spent</th>
                <th>Budget</th>
                <th>Calls</th>
                <th>Tokens</th>
              </tr>
            </thead>
            <tbody>
              {spend.map((row) => {
                const over = Number(row.spent_usd) >= Number(row.budget_usd);
                return (
                  <tr key={row.org_id} className={over ? "admin-spend-over" : undefined}>
                    <td>{row.org_name}</td>
                    <td>${Number(row.spent_usd).toFixed(2)}</td>
                    <td>${Number(row.budget_usd).toFixed(2)}</td>
                    <td>{row.calls}</td>
                    <td>{Number(row.tokens).toLocaleString("en-IN")}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        ) : (
          <p className="admin-spend-empty">No AI usage recorded this month.</p>
        )}
      </section>

      <section className="admin-note">
        <h2>Where the next OTR session should look</h2>
        <p>
          Thin coverage is a signal, not a gap to hide. The{" "}
          <a href="/knowledge-gaps">knowledge gaps</a> view ranks sectors by how
          few published insights they hold, which is what turns this from an
          archive into a way of deciding what to examine next.
        </p>
      </section>
    </div>
  );
}
