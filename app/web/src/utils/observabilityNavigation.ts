/** Build-time administrator-configured HTTPS Grafana landing URL; never from user input. */
export function grafanaLandingUrl(value: unknown): string | null {
  if (typeof value !== 'string' || value.length > 2048 || value !== value.trim()
      || !value.startsWith('https://') || /[\s\\\u0000-\u001f\u007f?#]/.test(value)) return null
  try {
    const url = new URL(value)
    if (url.protocol !== 'https:' || !url.hostname || url.username || url.password
        || url.search || url.hash) return null
    return url.href
  } catch { return null }
}

/** A successful basic health response proves API reachability only. */
export function basicHealthReachable(value: unknown): boolean {
  if (!value || typeof value !== 'object') return false
  const envelope = value as { code?: unknown; data?: unknown }
  if (!envelope.data || typeof envelope.data !== 'object') return false
  const data = envelope.data as { status?: unknown; service?: unknown }
  return envelope.code === 'SUCCESS' && data.status === 'UP' && data.service === 'matrix-prp-backend'
}
