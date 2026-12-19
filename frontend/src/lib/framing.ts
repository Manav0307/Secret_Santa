/** True when the page is embedded in a frame (any origin). */
export function isFramed(win: Window = window): boolean {
  try {
    return win.self !== win.top
  } catch {
    return true // a cross-origin parent can make even the comparison throw
  }
}
