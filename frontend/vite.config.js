import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";
import path from "node:path";

// https://vitejs.dev/config/
export default defineConfig(({ mode }) => {
  // Load every var in .env (no prefix filter) so both VITE_* and the legacy
  // REACT_APP_* names are accessible to the config.
  const env = loadEnv(mode, process.cwd(), "");

  // Resolve the backend URL with sensible fallbacks:
  //   1. VITE_BACKEND_URL (idiomatic Vite name)
  //   2. REACT_APP_BACKEND_URL (legacy CRA name, kept for back-compat)
  //   3. http://127.0.0.1:8000 (local dev default — matches `uvicorn server:app`)
  const backendUrl =
    env.VITE_BACKEND_URL ||
    env.REACT_APP_BACKEND_URL ||
    "http://127.0.0.1:8000";

  // HMR override is ONLY applied when explicitly configured (e.g. for a HTTPS
  // reverse-proxied preview). On plain localhost we leave Vite's defaults
  // (ws on the same origin) — anything else breaks dev with ERR_CONNECTION_REFUSED.
  const hmrClientPort = env.VITE_HMR_CLIENT_PORT
    ? Number(env.VITE_HMR_CLIENT_PORT)
    : undefined;
  const hmrProtocol = env.VITE_HMR_PROTOCOL || undefined;

  const hmr =
    hmrClientPort || hmrProtocol
      ? { clientPort: hmrClientPort, protocol: hmrProtocol }
      : true; // = use Vite defaults

  return {
    plugins: [react()],
    resolve: {
      alias: {
        "@": path.resolve(__dirname, "src"),
      },
    },
    define: {
      // Back-compat: keep any existing `process.env.REACT_APP_BACKEND_URL`
      // references working without code changes.
      "process.env.REACT_APP_BACKEND_URL": JSON.stringify(backendUrl),
      // Idiomatic Vite — also expose under the new name.
      "import.meta.env.VITE_BACKEND_URL": JSON.stringify(backendUrl),
    },
    server: {
      host: "0.0.0.0",
      port: 3000,
      strictPort: true,
      hmr,
      // Required for preview hostnames behind the platform proxy.
      allowedHosts: true,
    },
    preview: {
      host: "0.0.0.0",
      port: 3000,
    },
  };
});
