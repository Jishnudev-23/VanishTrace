import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Local only: the dev server and the API both listen on 127.0.0.1.
export default defineConfig({
  plugins: [react()],
  server: {
    host: "127.0.0.1",
    port: 5173,
    strictPort: true,
    proxy: { "/api": "http://127.0.0.1:8765" },
  },
  preview: { host: "127.0.0.1" },
});
