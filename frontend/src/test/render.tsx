import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import type { ReactElement, ReactNode } from 'react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router'
import { vi } from 'vitest'
import { setTokenProvider } from '../api/client'
import type { Me } from '../api/types'
import { AuthContext, type AuthContextValue, type AuthState } from '../auth/context'
import { ToastProvider } from '../components/ui/ToastProvider'

export const SIGNED_IN: AuthState = {
  status: 'signedIn',
  user: { userId: 'user-1', email: 'test1@example.com' },
}

export const ME: Me = {
  userId: 'user-1',
  email: 'test1@example.com',
  displayName: 'Manav Motiramani',
  timezone: 'Asia/Kolkata',
  emailNotifications: true,
  limits: { organizedActive: 2, organizedMax: 10, participatingActive: 5, participatingMax: 25 },
  createdAt: '2026-12-01T00:00:00Z',
  updatedAt: null,
}

export function fakeAuth(state: AuthState = SIGNED_IN): AuthContextValue {
  return { state, refresh: vi.fn(async () => {}), signOut: vi.fn(async () => {}) }
}

/** Shows the current URL, so tests can assert redirects. */
export function LocationProbe() {
  const location = useLocation()
  return <div data-testid="location">{location.pathname + location.search}</div>
}

interface Options {
  /** A URL, or a location with router state (e.g. what navigate() passed). */
  route?: string | { pathname: string; search?: string; state?: unknown }
  path?: string
  auth?: AuthContextValue
  extraRoutes?: ReactNode
  /** Pre-loads GET /me, as RequireAuth guarantees in the app. */
  me?: Me
}

/** Renders `ui` at `route` inside the app's providers, with a fake auth context and API token. */
export function renderWithProviders(ui: ReactElement, options: Options = {}) {
  const { route = '/', path = '*', auth = fakeAuth(), extraRoutes, me } = options
  setTokenProvider(async () => 'test-token')
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: Infinity }, mutations: { retry: false } },
  })
  if (me) queryClient.setQueryData(['me'], me)
  const result = render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[route]}>
        <AuthContext.Provider value={auth}>
          <ToastProvider>
            <Routes>
              <Route path={path} element={ui} />
              {extraRoutes}
            </Routes>
          </ToastProvider>
        </AuthContext.Provider>
      </MemoryRouter>
    </QueryClientProvider>,
  )
  return { ...result, auth, queryClient }
}
