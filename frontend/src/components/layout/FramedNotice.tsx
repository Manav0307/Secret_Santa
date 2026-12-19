/**
 * Shown instead of the app when it is loaded inside a frame (clickjacking protection). The host
 * can't send X-Frame-Options or a frame-ancestors CSP for a static site, so the app refuses itself.
 */
export function FramedNotice() {
  return (
    <main style={{ fontFamily: 'sans-serif', padding: 24, textAlign: 'center' }}>
      <p>For your security, Secret Santa can't be shown inside another page.</p>
      <a href={window.location.href} target="_top" rel="noopener noreferrer">
        Open Secret Santa in its own tab
      </a>
    </main>
  )
}
