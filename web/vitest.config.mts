import { fileURLToPath } from "node:url";

import { defineConfig } from "vitest/config";

// Unit tests for plain TypeScript modules (no React components, no browser),
// so the Node environment is enough. `@/` resolves like it does in tsconfig.
export default defineConfig({
  resolve: {
    alias: { "@": fileURLToPath(new URL(".", import.meta.url)) },
  },
  test: {
    environment: "node",
    include: ["**/*.test.ts"],
    exclude: ["node_modules/**", ".next/**", ".next-admin/**"],
  },
});
