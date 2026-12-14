import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Proxy /api -> FastAPI (api/) de dev khong vuong CORS; production co the
// serve dist/ sau reverse proxy chung voi API.
export default defineConfig({
  plugins: [react()],
  build: {
    target: "es2020",
    rollupOptions: {
      output: {
        manualChunks: {
          "vendor-react": ["react", "react-dom", "react-router-dom"],
          "vendor-query": ["@tanstack/react-query"],
        },
      },
    },
  },
  server: {
    proxy: {
      "/api": {
        target: "http://localhost:8000",
        changeOrigin: true,
      },
    },
  },
});
