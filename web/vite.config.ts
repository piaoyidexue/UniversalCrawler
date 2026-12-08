import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// 开发环境将 /api 代理到 FastAPI 后台（8000），生产由 Nginx 反代
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: "http://localhost:8000",
        changeOrigin: true,
      },
    },
  },
  build: {
    outDir: "dist",
    sourcemap: false,
    rollupOptions: {
      output: {
        manualChunks: {
          react: ["react", "react-dom", "react-router-dom"],
          antd: ["antd", "@ant-design/icons"],
          charts: ["@ant-design/charts"],
          vendor: ["axios", "dayjs"],
        },
      },
    },
  },
});
