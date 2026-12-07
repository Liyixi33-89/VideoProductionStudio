import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 5173,
    proxy: {
      // 前端开发时把 API 请求代理到 TS 网关（:4100）
      '/api': {
        target: 'http://127.0.0.1:4100',
        changeOrigin: true,
        // 网关把业务路由注册在根路径（/config/providers 等），前端统一用 /api 前缀
        rewrite: (path) => path.replace(/^\/api/, ''),
      },
    },
  },
});
