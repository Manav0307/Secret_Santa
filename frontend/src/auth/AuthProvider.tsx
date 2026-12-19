import { useQueryClient } from '@tanstack/react-query'
import { Hub } from 'aws-amplify/utils'
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { setUnauthenticatedHandler } from '../api/client'
import { currentUser, signOutEverywhere } from './cognito'
import { AuthContext, type AuthContextValue, type AuthState } from './context'

const SESSION_ENDED = 'Your session has ended. Please sign in again.'

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient()
  const [state, setState] = useState<AuthState>({ status: 'loading' })
  const signingOut = useRef(false)

  const refresh = useCallback(async () => {
    const user = await currentUser()
    setState(user ? { status: 'signedIn', user } : { status: 'signedOut' })
  }, [])

  const signOut = useCallback(
    async (notice?: string) => {
      if (signingOut.current) return
      signingOut.current = true
      try {
        await signOutEverywhere()
      } finally {
        // Nothing from the previous user (assignments included) stays in memory.
        queryClient.clear()
        setState({ status: 'signedOut', notice })
        signingOut.current = false
      }
    },
    [queryClient],
  )

  useEffect(() => {
    let cancelled = false
    void currentUser().then((user) => {
      if (!cancelled) setState(user ? { status: 'signedIn', user } : { status: 'signedOut' })
    })
    return () => {
      cancelled = true
    }
  }, [])

  useEffect(() => {
    setUnauthenticatedHandler(() => void signOut(SESSION_ENDED))
    return () => setUnauthenticatedHandler(() => {})
  }, [signOut])

  useEffect(
    () =>
      Hub.listen('auth', ({ payload }) => {
        if (payload.event === 'tokenRefresh_failure') void signOut(SESSION_ENDED)
      }),
    [signOut],
  )

  const value = useMemo<AuthContextValue>(() => ({ state, refresh, signOut }), [state, refresh, signOut])
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}
