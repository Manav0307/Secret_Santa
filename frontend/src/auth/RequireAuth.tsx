import { useEffect, type ReactNode } from 'react'
import { Navigate, useLocation } from 'react-router'
import { ApiError, friendlyMessage } from '../api/errors'
import { useMe } from '../api/me'
import { FullPage, FullPageLoader } from '../components/layout/FullPage'
import { Button } from '../components/ui/Button'
import { loginPath } from '../lib/safeNext'
import { useAuth } from './context'

/**
 * Signed-in pages only. Sends signed-out users to /login?next=<this page>, then loads
 * `GET /me` once (proves Cognito + JWT + CORS end to end). A 403 there means the account was
 * deleted or is being deleted, so the user is signed out with the server's message.
 */
export function RequireAuth({ children }: { children: ReactNode }) {
  const { state, signOut } = useAuth()
  const location = useLocation()
  const me = useMe(state.status === 'signedIn')
  const forbidden = me.error instanceof ApiError && me.error.status === 403

  useEffect(() => {
    if (forbidden) void signOut(me.error?.message || 'This account is no longer available.')
  }, [forbidden, me.error, signOut])

  if (state.status === 'loading') return <FullPageLoader />
  if (state.status === 'signedOut') {
    return <Navigate to={loginPath(location.pathname + location.search)} replace />
  }
  if (me.isPending || forbidden) return <FullPageLoader label="Loading your profile" />
  if (me.isError) {
    return (
      <FullPage>
        <div className="flex w-full max-w-md flex-col gap-gutter-md rounded-xl border-2 border-gold/60 bg-light-surface-container-lowest p-gutter-xl text-center text-light-on-surface shadow-md">
          <h1 className="font-headline text-headline-md">We couldn't load your profile</h1>
          <p className="font-body text-body-md text-light-on-surface-variant">{friendlyMessage(me.error)}</p>
          <div className="flex flex-wrap justify-center gap-gutter-sm">
            <Button onClick={() => void me.refetch()} icon="refresh">
              Try again
            </Button>
            <Button variant="outline" onClick={() => void signOut()}>
              Sign out
            </Button>
          </div>
        </div>
      </FullPage>
    )
  }
  return <>{children}</>
}
