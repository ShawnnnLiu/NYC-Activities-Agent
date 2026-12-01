import { fileURLToPath, URL } from "node:url";
import tailwind from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const apiTarget = process.env.PLANNER_API_TARGET ?? "http://127.0.0.1:8000";

export default defineConfig({
  root: fileURLToPath(new URL("./workspace", import.meta.url)),
  plugins: [react(), tailwind()],
  resolve: { alias: { "@": fileURLToPath(new URL("./workspace/src", import.meta.url)) } },
  server: {
    proxy: {
      "/api": apiTarget,
      "/legacy": apiTarget,
    },
  },
  build: {
    outDir: "../dist",
    emptyOutDir: true,
  },
});
