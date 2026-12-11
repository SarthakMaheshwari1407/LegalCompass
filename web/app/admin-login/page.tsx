"use client";

import { ArrowRight, Eye, Sparkles } from "lucide-react";
import Link from "next/link";
import { type FormEvent, useState } from "react";

import { Button } from "@/components/ui/Button";
import { Input } from "@/components/ui/Input";
import { OutlawedIndiaBrand } from "@/components/layout/BrandLogo";
import { DEMO_ACCOUNTS, DEMO_MODE, DEMO_PASSWORD } from "@/lib/demo";

export default function AdminLoginPage() {
  const [email, setEmail] = useState<string>(DEMO_MODE ? DEMO_ACCOUNTS.admin : "");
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
        body: JSON.stringify({ email: targetEmail, password: targetPass, mode: "admin" }),
      });
      let result: { error?: string } = {};
      try {
        result = (await response.json()) as { error?: string };
      } catch {
        throw new Error(
          `Admin sign-in request failed with status ${response.status} (${response.statusText || "Server error"}).`,
        );
      }

      if (!response.ok) {
        throw new Error(result.error ?? "Admin sign-in failed.");
      }

      window.location.replace("/dashboard");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Admin sign-in failed.");
    } finally {
      setLoading(false);
    }
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    await performLogin(email, password);
  }

  return (
    <main className="admin-login-shell">
      <form className="auth-form admin-login-form" onSubmit={submit}>
        <OutlawedIndiaBrand className="admin-login-brand" href="/admin-login" />
        <div>
          <span className="page-eyebrow">OutLawed India operations</span>
          <h2>Admin sign in</h2>
          <p>Central insight library, organization verification, and proposal decisions.</p>
        </div>

        {DEMO_MODE && (
          <div className="demo-credentials-card demo-credentials-admin">
            <div className="demo-credentials-head">
              <Sparkles size={14} />
              <strong>1-Click Admin Demo Login</strong>
            </div>
            <p>Operator administrator account:</p>
            <code>{DEMO_ACCOUNTS.admin}</code>
            <Button
              type="button"
              variant="secondary"
              className="demo-quick-btn"
              onClick={() => void performLogin(DEMO_ACCOUNTS.admin, DEMO_PASSWORD)}
              disabled={loading}
            >
              {loading ? "Signing in…" : "Quick Sign In as Admin →"}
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
          {loading ? "Checking access…" : "Continue to admin"}
          <ArrowRight size={16} />
        </Button>
        <p className="auth-switch"><Link href="/login">Return to reader feed</Link></p>
        <p className="auth-switch"><Link href="/organization-login">Organization sign in</Link></p>
      </form>
    </main>
  );
}
