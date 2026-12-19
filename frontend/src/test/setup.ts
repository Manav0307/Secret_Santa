import '@testing-library/jest-dom/vitest'
import { cleanup } from '@testing-library/react'
import { afterAll, afterEach, beforeAll } from 'vitest'
import { setTokenProvider } from '../api/client'
import { server } from './server'

// Any request without a matching handler fails the test (MSW v3: onUnhandledFrame).
beforeAll(() => server.listen({ onUnhandledFrame: 'error' }))
afterEach(() => {
  cleanup()
  server.resetHandlers()
  setTokenProvider(null)
})
afterAll(() => server.close())
