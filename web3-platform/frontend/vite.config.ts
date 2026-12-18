import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Everything is bundled locally: no CDN, no external fonts, no remote assets.
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      "/api": "http://localhost:3000",
      "/ws": { target: "ws://localhost:3000", ws: true },
    },
  },
  build: { sourcemap: false },
});
