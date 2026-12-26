/// <reference types="vitest/config" />
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// The app is served by the control API under /app (same origin as the API: strict CSP,
// SameSite=Strict cookies, Origin checks). `npm run dev` proxies API calls to a local API.
const API = process.env.API_URL ?? "http://localhost:8000";

export default defineConfig({
  base: "/app/",
  plugins: [react()],
  build: {
    outDir: "dist",
    emptyOutDir: true,
    sourcemap: false,
    assetsInlineLimit: 0,
    modulePreload: { polyfill: false },
    // the libraries change rarely: a file of their own stays in the browser's cache after a deploy
    rolldownOptions: {
      output: {
        codeSplitting: {
          groups: [{ name: "vendor", test: /node_modules/ }],
        },
      },
    },
  },
  server: {
    proxy: {
      "^/(?!app(/|$)).*": {
        target: API,
        ws: true,
        // the API checks Origin against API_ORIGIN
        headers: { origin: API },
      },
    },
  },
  test: {
    environment: "node", // files that need a DOM say so: // @vitest-environment jsdom
    include: ["src/**/*.test.{ts,tsx}"],
  },
});
