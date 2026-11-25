import { defineConfig } from 'vite'

// 开发期把 /api 代理到后端，前端代码统一写 /api/xxx，浏览器层面同源、无跨域
export default defineConfig({
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
})
