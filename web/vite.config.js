import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In dev, the API runs on :8000 (`amber-site serve`); in production FastAPI serves web/dist itself.
export default defineConfig({
  plugins: [react()],
  // The shared Ideal viewer lives outside web/ and uses the same Three.js instance.
  resolve: { dedupe: ["three"] },
  server: { proxy: { "/api": "http://127.0.0.1:8000", "/mcp": "http://127.0.0.1:8000", "/upload": "http://127.0.0.1:8000", "/map": "http://127.0.0.1:8000", "/room": "http://127.0.0.1:8000", "/rooms": "http://127.0.0.1:8000" } },
  build: { outDir: "dist", sourcemap: false },
});
