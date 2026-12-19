import react from '@vitejs/plugin-react'
import { loadEnv } from 'vite'
import { defineConfig } from 'vitest/config'
import { cspPlugin } from './csp'

export default defineConfig(({ mode }) => ({
  plugins: [react(), cspPlugin(loadEnv(mode, process.cwd(), 'VITE_'))],
  server: { port: 5173, strictPort: true },
  preview: { port: 5173, strictPort: true },
  // Never inline assets as data: URLs: the CSP (font-src 'self') blocks inlined fonts.
  build: { sourcemap: false, assetsInlineLimit: 0 },
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
    css: false,
    restoreMocks: true,
    env: {
      VITE_API_URL: 'https://api.test/v1',
      VITE_USER_POOL_ID: 'ap-southeast-2_TEST',
      VITE_USER_POOL_CLIENT_ID: 'testclient',
      VITE_STAGE: 'dev',
    },
  },
}))
