/** True for an absolute https:// URL with a host and no whitespace or control characters. */
export function isHttpsUrl(value: string): boolean {
  if (!value || /\s/.test(value) || [...value].some((c) => c.charCodeAt(0) < 32)) return false
  try {
    const url = new URL(value)
    return url.protocol === 'https:' && Boolean(url.hostname)
  } catch {
    return false
  }
}

/** The URL if it is safe to link to (https only), else null: never render javascript: or http: links. */
export function safeExternalUrl(value: string | null | undefined): string | null {
  return value && isHttpsUrl(value) ? value : null
}

/** Host name for showing a link compactly ("bluetokaicoffee.com"). */
export function linkHost(value: string): string {
  try {
    return new URL(value).hostname.replace(/^www\./, '')
  } catch {
    return value
  }
}
