import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// Build output goes to dist/, which the nginx stage serves on :8080.
export default defineConfig({
  plugins: [vue()],
  server: {
    host: true,
    port: 5173,
    // Same-origin /api in dev, mirroring the nginx proxy used in the container.
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true,
      },
    },
  },
})
