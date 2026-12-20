import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  // Separate caches: a running dev server's pre-bundled deps made Vitest fail to load ("failed to find the runner").
  cacheDir: process.env.VITEST ? "node_modules/.vite-test" : "node_modules/.vite",
  server: { port: 5173 },
  test: {
    environment: "jsdom",
    include: ["src/**/*.test.{ts,tsx}"],
  },
} as Parameters<typeof defineConfig>[0]);
