import { afterEach, describe, expect, it, vi } from "vitest";

import { authCookieName, supabaseServerUrl } from "./config";

afterEach(() => {
  vi.unstubAllEnvs();
});

describe("authCookieName", () => {
  it("matches the name supabase-js gives the session cookie", () => {
    expect(authCookieName("http://127.0.0.1:54321")).toBe("sb-127-auth-token");
    expect(authCookieName("https://abcdefgh.supabase.co")).toBe("sb-abcdefgh-auth-token");
  });
});

describe("supabaseServerUrl", () => {
  it("uses the public URL when no internal URL is set", () => {
    vi.stubEnv("NEXT_PUBLIC_SUPABASE_URL", "http://127.0.0.1:54321");
    vi.stubEnv("SUPABASE_INTERNAL_URL", "");
    expect(supabaseServerUrl()).toBe("http://127.0.0.1:54321");
  });

  it("prefers the internal URL for server-side calls", () => {
    vi.stubEnv("NEXT_PUBLIC_SUPABASE_URL", "http://127.0.0.1:54321");
    vi.stubEnv("SUPABASE_INTERNAL_URL", "http://host.docker.internal:54321");
    expect(supabaseServerUrl()).toBe("http://host.docker.internal:54321");
  });
});
