import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import path from 'path'

// Inside docker-compose the API is reachable as novera_backend; running
// locally, set VITE_PROXY_TARGET=http://localhost:8000.
const apiTarget = process.env.VITE_PROXY_TARGET || 'http://novera_backend:8000'

export default defineConfig({
  plugins: [react()],

  // Overridable because some Windows setups lock node_modules/.vite.
  cacheDir: process.env.VITE_CACHE_DIR || 'node_modules/.vite',

  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
    },
  },

  server: {
    host: '0.0.0.0',
    port: 5173,
    watch: {
      usePolling: true,   // needed for Docker volume mounts on Windows/macOS
    },
    proxy: {
      '/api': { target: apiTarget, changeOrigin: true, secure: false },
      '/uploads': { target: apiTarget, changeOrigin: true, secure: false },
    },
  },
})
