/// <reference types="vitest/config" />
import path from "node:path";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// O build vai para ../app/web, de onde o FastAPI serve a interface (rotas "/" e "/settings/*").
// Em desenvolvimento (npm run dev), as chamadas de API são encaminhadas ao FastAPI em :8000.
const API = process.env.OCTORA_API ?? "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": path.resolve(import.meta.dirname, "src") } },
  build: { outDir: "../app/web", emptyOutDir: true },
  server: {
    proxy: {
      "/debug": API,
      "/download-stream": API,
      "/download": API,
      "/file": API,
      "/health": API,
    },
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test/setup.ts"],
    css: false,
  },
});
