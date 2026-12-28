import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dev server on loopback only; /api is proxied to the backend (contract R1: the backend
// allows this origin through its dev_allowed_origins setting). Production: the backend
// serves dist/ itself, same origin, no proxy.
export default defineConfig({
  plugins: [react()],
  server: {
    host: "127.0.0.1",
    port: 5173,
    strictPort: true,
    proxy: {
      "/api": { target: "http://127.0.0.1:8790", changeOrigin: false },
    },
  },
  // Nothing becomes a data: address: the engine's content policy allows fonts and scripts only as files.
  // The app is served from this computer, so one script file is simpler than several and quick enough.
  build: { outDir: "dist", sourcemap: true, assetsInlineLimit: 0, chunkSizeWarningLimit: 1200 },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test-setup.ts"],
    // contrast.test.ts and shell.test.ts read these as text
    css: { include: [/(tokens|fonts)\.css/] },
  },
});
