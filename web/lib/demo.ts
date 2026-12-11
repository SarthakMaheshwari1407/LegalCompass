// Demo mode: the one-click sign-in cards for the seeded demo accounts.
//
// Client components read this, so it is fixed when the app is built
// (NEXT_PUBLIC_DEMO_MODE). Defaults: on in `next dev`, off in a production
// build, so a private deployment never shows the seeded accounts' password.
export const DEMO_MODE = process.env.NEXT_PUBLIC_DEMO_MODE
  ? process.env.NEXT_PUBLIC_DEMO_MODE === "true"
  : process.env.NODE_ENV !== "production";

// supabase/seed.py creates these accounts with SEED_PASSWORD. Empty outside
// demo mode, so the password never ships in a private deployment's bundle.
export const DEMO_PASSWORD = DEMO_MODE
  ? process.env.NEXT_PUBLIC_DEMO_PASSWORD || "ChangeMe123!seed"
  : "";

export const DEMO_ACCOUNTS = {
  reader: "reader@seed.outlawedotr.local",
  organization: "kslsa@seed.outlawedotr.local",
  admin: "admin.outlawedindia@seed.outlawedotr.local",
} as const;
