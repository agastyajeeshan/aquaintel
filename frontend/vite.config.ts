import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

const backendPort = process.env.AQUAINTEL_BACKEND_PORT || '8000'
const proxy = {
  '/api': { target: `http://127.0.0.1:${backendPort}`, changeOrigin: true },
  '/ws': { target: `ws://127.0.0.1:${backendPort}`, ws: true },
}

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    proxy,
  },
  preview: {
    proxy,
  },
  build: {
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (id.includes('node_modules')) {
            if (id.includes('react') || id.includes('react-dom')) {
              return 'vendor-react';
            }
            if (id.includes('recharts')) {
              return 'vendor-recharts';
            }
            if (id.includes('lucide-react')) {
              return 'vendor-lucide';
            }
          }
        },
      },
    },
    chunkSizeWarningLimit: 600,
  },
})
