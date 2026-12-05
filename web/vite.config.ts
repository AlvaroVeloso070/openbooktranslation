import { fileURLToPath, URL } from 'node:url'
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

// The built UI ships inside the Python package and is served by FastAPI (ADR 0009). Hashed
// assets go under `_app/immutable/`, which the server caches for a year and the packaging checks
// (scripts/check_dist.py, scripts/wheel_smoke.py) look for.
const STATIC_OUT = fileURLToPath(new URL('../src/openbooktranslation/server/static', import.meta.url))

// `pnpm dev` forwards /api to a running `obt serve --port 8765` (OBT_API to change). The server
// only accepts writes from its own origin, so the proxy presents that origin.
const API = process.env.OBT_API ?? 'http://127.0.0.1:8765'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) },
  },
  build: {
    outDir: STATIC_OUT,
    emptyOutDir: true,
    assetsDir: '_app/immutable',
    // Fonts must stay files (not data: URLs) so the wheel ships them as woff2.
    assetsInlineLimit: 0,
    chunkSizeWarningLimit: 1500,
  },
  server: {
    proxy: {
      '/api': {
        target: API,
        changeOrigin: true,
        configure: (proxy) => proxy.on('proxyReq', (request) => request.setHeader('origin', API)),
      },
    },
  },
  test: {
    environment: 'jsdom',
    include: ['src/**/*.test.{ts,tsx}'],
    setupFiles: ['./vitest-setup.ts'],
    css: false,
    expect: { requireAssertions: true },
  },
})
