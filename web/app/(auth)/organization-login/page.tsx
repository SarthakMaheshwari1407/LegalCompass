"use client";

import { ArrowRight, Building2, Eye, ShieldCheck, Sparkles } from "lucide-react";
import Link from "next/link";
import { type FormEvent, useState } from "react";

import { Button } from "@/components/ui/Button";
import { Input } from "@/components/ui/Input";
import { LegalCompassBrand } from "@/components/layout/BrandLogo";
import { DEMO_ACCOUNTS, DEMO_MODE, DEMO_PASSWORD } from "@/lib/demo";

export default function OrganizationLoginPage() {
  const [email, setEmail] = useState<string>(DEMO_MODE ? DEMO_ACCOUNTS.organization : "");
  const [password, setPassword] = useState(DEMO_MODE ? DEMO_PASSWORD : "");
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  async function performLogin(targetEmail: string, targetPass: string) {
    setError(null);
    setLoading(true);

    try {
      const response = await fetch("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email: targetEmail, password: targetPass, mode: "organization" }),
      });
      let result: { error?: string } = {};
      try {
        result = (await response.json()) as { error?: string };
      } catch {
        throw new Error(
          `Organization sign-in request failed with status ${response.status} (${response.statusText || "Server error"}).`,
        );
      }
      if (!response.ok) throw new Error(result.error ?? "Organization sign-in failed.");
      window.location.replace("/feed");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Organization sign-in failed.");
    } finally {
      setLoading(false);
    }
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    await performLogin(email, password);
  }

  return (
    <main className="auth-shell">
      <section className="auth-story auth-story-organization">
        <LegalCompassBrand className="auth-brand" />
        <div>
          <span className="auth-eyebrow">Verified organization workspace</span>
          <h1>Bring field evidence into the shared library.</h1>
          <p>Submit insights and source material, then track OutLawed India&rsquo;s review before publication.</p>
        </div>
        <p className="auth-trust"><ShieldCheck size={17} /> Publishing access is available only after organization verification.</p>
      </section>

      <section className="auth-form-column">
        <form className="auth-form" onSubmit={submit}>
          <Building2 size={28} className="admin-login-icon" aria-hidden="true" />
          <div>
            <span className="page-eyebrow">Firm / NGO access</span>
            <h2>Organization sign in</h2>
            <p>Use the verified organization account issued through the approval process.</p>
          </div>

          {DEMO_MODE && (
            <div className="demo-credentials-card">
              <div className="demo-credentials-head">
                <Sparkles size={14} />
                <strong>1-Click Organization Demo Login</strong>
              </div>
              <p>Pre-verified organization (KSLSA):</p>
              <code>{DEMO_ACCOUNTS.organization}</code>
              <Button
                type="button"
                variant="secondary"
                className="demo-quick-btn"
                onClick={() => void performLogin(DEMO_ACCOUNTS.organization, DEMO_PASSWORD)}
                disabled={loading}
              >
                {loading ? "Signing in…" : "Quick Sign In as Organization →"}
              </Button>
            </div>
          )}

          <label>
            Email address
            <Input
              type="email"
              autoComplete="email"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              required
            />
          </label>
          <label>
            Password
            <span className="password-wrap">
              <Input
                type={showPassword ? "text" : "password"}
                autoComplete="current-password"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                required
              />
              <button
                type="button"
                onClick={() => setShowPassword((val) => !val)}
                aria-label={showPassword ? "Hide password" : "Show password"}
              >
                <Eye size={17} />
              </button>
            </span>
          </label>
          {error ? <p className="form-error" role="alert">{error}</p> : null}
          <Button type="submit" disabled={loading}>
            {loading ? "Checking organization…" : "Continue to workspace"}
            <ArrowRight size={16} />
          </Button>
          <p className="auth-switch">Need organization access? <Link href="/organization-signup">Apply here</Link></p>
          <p className="auth-switch">Reading only? <Link href="/login">Reader sign in</Link></p>
          <p className="auth-switch">Platform administrator? <Link href="/admin-login">Admin portal</Link></p>
        </form>
      </section>
    </main>
  );
}
