import { defineConfig, type UserConfig } from "vite";
import react from "@vitejs/plugin-react";

// `mode` is "test" under Vitest, "development" for the dev server and "production" for builds.
// Using it instead of process.env.VITEST keeps this file free of Node type definitions.
export default defineConfig(({ mode }) => ({
  plugins: [react()],
  // Separate caches: a running dev server's pre-bundled deps made Vitest fail to load ("failed to find the runner").
  cacheDir: mode === "test" ? "node_modules/.vite-test" : "node_modules/.vite",
  server: { port: 5173 },
  test: {
    environment: "jsdom",
    include: ["src/**/*.test.{ts,tsx}"],
  },
}) as UserConfig);
