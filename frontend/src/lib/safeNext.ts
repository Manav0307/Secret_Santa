/**
 * Where to go after sign-in. Only paths inside this app are allowed, so a crafted
 * `/login?next=https://evil.example` link can't send the user to another site.
 */
export function safeNext(next: string | null | undefined, fallback = '/'): string {
  if (!next) return fallback
  if (!next.startsWith('/') || next.startsWith('//') || next.startsWith('/\\')) return fallback
  if (next.startsWith('/login')) return fallback
  return next
}

/** `/login?next=<current path>` for the route guard. */
export function loginPath(currentPath: string): string {
  const next = safeNext(currentPath, '')
  return next && next !== '/' ? `/login?next=${encodeURIComponent(next)}` : '/login'
}
