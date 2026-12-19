import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

export default defineConfig({
  plugins: [react()],
  server: { port: 5173, strictPort: true },
  preview: { port: 5173, strictPort: true },
  build: { sourcemap: false },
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
})
