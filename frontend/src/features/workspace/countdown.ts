/** Time left as "2d 4h left", "14h 22m left", "4m 12s left", "42s left", or "Expired". */
export function formatCountdown(ms: number): string {
  if (!Number.isFinite(ms) || ms <= 0) return 'Expired'
  const total = Math.floor(ms / 1000)
  const days = Math.floor(total / 86_400)
  const hours = Math.floor((total % 86_400) / 3600)
  const minutes = Math.floor((total % 3600) / 60)
  const seconds = total % 60
  if (days > 0) return `${days}d ${hours}h left`
  if (hours > 0) return `${hours}h ${minutes}m left`
  if (minutes > 0) return `${minutes}m ${seconds}s left`
  return `${seconds}s left`
}

/** Under an hour left: shown in the warning colour. */
export function isUrgent(ms: number): boolean {
  return ms > 0 && ms < 3_600_000
}

/** How often a countdown needs to re-render: every second in the last hour, else every 30 s. */
export function tickInterval(ms: number): number {
  return ms > 0 && ms < 3_600_000 ? 1000 : 30_000
}
