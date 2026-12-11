"use client";

import { ArrowRight, Eye, ShieldCheck, Sparkles } from "lucide-react";
import Link from "next/link";
import { type FormEvent, useState } from "react";

import { Button } from "@/components/ui/Button";
import { Input } from "@/components/ui/Input";
import { LegalCompassBrand } from "@/components/layout/BrandLogo";
import { DEMO_ACCOUNTS, DEMO_MODE, DEMO_PASSWORD } from "@/lib/demo";

export default function LoginPage() {
  const [email, setEmail] = useState<string>(DEMO_MODE ? DEMO_ACCOUNTS.reader : "");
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
        body: JSON.stringify({ email: targetEmail, password: targetPass, mode: "reader" }),
      });
      let result: { error?: string } = {};
      try {
        result = (await response.json()) as { error?: string };
      } catch {
        throw new Error(
          `Sign-in request failed with status ${response.status} (${response.statusText || "Server error"}).`,
        );
      }

      if (!response.ok) {
        throw new Error(result.error ?? "We could not sign you in.");
      }

      const nextPath = new URLSearchParams(window.location.search).get("next");
      const destination =
        nextPath?.startsWith("/") && !nextPath.startsWith("//")
          ? nextPath
          : "/feed";

      window.location.replace(destination);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "We could not sign you in.");
    } finally {
      setLoading(false);
    }
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    await performLogin(email, password);
  }

  return (
    <main className="auth-shell">
      <section className="auth-story">
        <LegalCompassBrand className="auth-brand" />
        <div>
          <span className="auth-eyebrow">Verified knowledge to action</span>
          <h1>The hard-won lessons should travel.</h1>
          <p>Find what worked, what failed, and the conditions that matter before adapting a legal-aid intervention.</p>
        </div>
        <p className="auth-trust"><ShieldCheck size={17} /> Organizations and submissions are reviewed by OutLawed India.</p>
      </section>

      <section className="auth-form-column">
        <form className="auth-form" onSubmit={handleSubmit}>
          <div>
            <span className="page-eyebrow">Reader access</span>
            <h2>Sign in to read OTR</h2>
            <p>Browse the verified practice knowledge feed. Reader accounts cannot publish or moderate.</p>
          </div>

          {DEMO_MODE && (
            <div className="demo-credentials-card">
              <div className="demo-credentials-head">
                <Sparkles size={14} />
                <strong>1-Click Reader Demo Login</strong>
              </div>
              <p>Pre-configured verified test account:</p>
              <code>{DEMO_ACCOUNTS.reader}</code>
              <Button
                type="button"
                variant="secondary"
                className="demo-quick-btn"
                onClick={() => void performLogin(DEMO_ACCOUNTS.reader, DEMO_PASSWORD)}
                disabled={loading}
              >
                {loading ? "Signing in…" : "Quick Sign In as Reader →"}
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
            {loading ? "Signing in…" : "Sign in"}
            <ArrowRight size={16} />
          </Button>
          <p className="auth-switch">New to OTR? <Link href="/signup">Create an account</Link></p>
          <p className="auth-switch">Represent a firm or NGO? <Link href="/organization-login">Organization sign in</Link></p>
          <p className="auth-switch">Platform administrator? <Link href="/admin-login">Admin portal</Link></p>
        </form>
      </section>
    </main>
  );
}
