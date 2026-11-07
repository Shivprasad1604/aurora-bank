import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Dev server proxies the BFF so the session cookie stays same-origin (no tokens in the browser).
const bff = process.env.BFF_URL ?? "http://localhost:8080";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { "/api": { target: bff, changeOrigin: false }, "/auth": { target: bff, changeOrigin: false } },
  },
  build: {
    sourcemap: false,
    rollupOptions: {
      output: {
        manualChunks: { react: ["react", "react-dom", "react-router-dom"] },
      },
    },
  },
});
