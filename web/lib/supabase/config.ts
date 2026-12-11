// Where the server reaches Supabase, and what the auth cookie is called.
//
// Usually both come from NEXT_PUBLIC_SUPABASE_URL. Inside Docker they can't:
// the browser reaches local Supabase at 127.0.0.1:54321, but inside a
// container 127.0.0.1 is the container itself. SUPABASE_INTERNAL_URL (server
// only) gives the server its own address, e.g. http://host.docker.internal:54321.

/** The URL server-side code uses to call Supabase. */
export function supabaseServerUrl(): string | undefined {
  return process.env.SUPABASE_INTERNAL_URL || process.env.NEXT_PUBLIC_SUPABASE_URL;
}

/**
 * supabase-js names the session cookie after the Supabase host
 * ("sb-127-auth-token" for 127.0.0.1). The server must use the name derived
 * from the PUBLIC url, or it would look for a different cookie than the one
 * the browser writes whenever SUPABASE_INTERNAL_URL is set.
 */
export function authCookieName(publicUrl: string): string {
  return `sb-${new URL(publicUrl).hostname.split(".")[0]}-auth-token`;
}
