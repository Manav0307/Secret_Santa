/*
 * Remembers that the viewer unwrapped their assignment, per exchange and draw version, so a new
 * draw (after a withdrawal) is wrapped again. Only a flag is stored, never the assignment, and only
 * in sessionStorage: it is gone when the tab closes (design §7.6).
 */

const PREFIX = 'santa.revealed'

export function revealKey(exchangeId: string, drawVersion: number): string {
  return `${PREFIX}:${exchangeId}:v${drawVersion}`
}

function storage(): Storage | null {
  try {
    return window.sessionStorage
  } catch {
    return null // storage disabled: the card simply starts wrapped every time
  }
}

export function isRevealed(exchangeId: string, drawVersion: number): boolean {
  return storage()?.getItem(revealKey(exchangeId, drawVersion)) === '1'
}

export function rememberReveal(exchangeId: string, drawVersion: number): void {
  try {
    storage()?.setItem(revealKey(exchangeId, drawVersion), '1')
  } catch {
    // quota or privacy mode: not remembering is fine
  }
}

export function forgetReveal(exchangeId: string, drawVersion: number): void {
  storage()?.removeItem(revealKey(exchangeId, drawVersion))
}
