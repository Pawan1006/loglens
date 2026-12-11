import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    // In development, the browser talks to Vite, and Vite forwards /api to the backend.
    // This is why the backend needs no CORS setup.
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true,
      },
    },
  },
  test: {
    // Only look for tests in src, never in node_modules or dist.
    include: ['src/**/*.test.ts', 'src/**/*.test.tsx'],
  },
})