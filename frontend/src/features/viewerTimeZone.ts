import { useMe } from '../api/me'
import { browserTimeZone } from '../lib/format'

/**
 * The zone dates are shown in: the profile's timezone, or the browser's while the profile still
 * has the sign-up default "UTC".
 */
export function viewerTimeZone(profileZone: string | null | undefined): string {
  return profileZone && profileZone !== 'UTC' ? profileZone : browserTimeZone()
}

export function useViewerTimeZone(): string {
  const me = useMe()
  return viewerTimeZone(me.data?.timezone)
}
