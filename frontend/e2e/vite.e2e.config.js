import { defineConfig, mergeConfig } from "vite";
import base from "../vite.config.js";
import { fileURLToPath } from "node:url";

// R3-20: the e2e run uses its OWN backend and vite ports so it never touches the dev servers on :8001 / :5173.
// Defaults: backend 127.0.0.1:8011, vite 5183. The normal vite.config.js is unchanged.
const API = process.env.E2E_API_URL || "http://127.0.0.1:8011";
const PORT = Number(process.env.E2E_WEB_PORT || 5183);

export default mergeConfig(
  base,
  defineConfig({
    // frontend/.env points the browser at :8001 (the dev backend). The e2e run points it at ITS OWN backend instead.
    // Billing routes live at /billing (also a SPA route prefix), so a same-origin proxy cannot serve them: the
    // browser calls the e2e backend directly (CORS origin allowed in reset-backend.sh).
    define: { "import.meta.env.VITE_API_BASE_URL": JSON.stringify(API) },
    root: fileURLToPath(new URL("..", import.meta.url)),
    server: { port: PORT, strictPort: true, host: "127.0.0.1", proxy: { "/api": { target: API, changeOrigin: true } } },
  }),
);
