import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";

// Mirrors chat-ui/vite.config.ts. The dev server proxies /dashboard/* to the
// clinical-agent FastAPI service (where the BFF is mounted). Env-driven so the
// same config works against a local agent (default) or a staging deploy.
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "");
  const target = env.VITE_DEV_PROXY_TARGET || "http://127.0.0.1:8000";
  let base = env.VITE_BASE_PATH || "/";
  if (base !== "/" && !base.endsWith("/")) {
    base = `${base}/`;
  }
  return {
    base,
    plugins: [react()],
    server: {
      port: 5173,
      proxy: {
        "/dashboard": {
          target,
          changeOrigin: true,
        },
      },
    },
  };
});
