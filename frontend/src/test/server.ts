import { setupServer } from 'msw/node'

/** Matches VITE_API_URL in vite.config.ts (test.env). */
export const API = 'https://api.test/v1'

/** Mock API for tests. Each test adds its own handlers with server.use(...). */
export const server = setupServer()
