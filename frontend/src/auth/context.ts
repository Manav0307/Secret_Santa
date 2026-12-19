import { createContext, useContext } from 'react'
import type { SessionUser } from './cognito'

export type AuthState =
  | { status: 'loading' }
  | { status: 'signedOut'; notice?: string }
  | { status: 'signedIn'; user: SessionUser }

export interface AuthContextValue {
  state: AuthState
  /** Re-reads the Amplify session (after sign-in). */
  refresh: () => Promise<void>
  /** Signs out, clears every cached response, and optionally shows a notice on the login page. */
  signOut: (notice?: string) => Promise<void>
}

export const AuthContext = createContext<AuthContextValue | null>(null)

export function useAuth(): AuthContextValue {
  const value = useContext(AuthContext)
  if (!value) throw new Error('useAuth must be used inside <AuthProvider>')
  return value
}
