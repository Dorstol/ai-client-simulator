// Percent-encoding can be nested (%252e is %2e is "."); three rounds cover any realistic attempt.
const DECODE_ROUNDS = 3

/**
 * True when the path (query ignored) has a `.` or `..` segment in any percent-encoding, a
 * backslash, or an encoded slash, any of which could walk the proxied request out of /api/v1 on
 * the backend; also for malformed percent-encoding.
 */
export function isUnsafeProxyPath(path: string): boolean {
  const pathname = path.split('?', 1)[0] ?? ''
  for (const raw of pathname.split('/')) {
    let segment = raw
    for (let round = 0; round < DECODE_ROUNDS; round += 1) {
      let decoded: string
      try {
        decoded = decodeURIComponent(segment)
      } catch {
        return true
      }
      if (decoded === segment) break
      segment = decoded
    }
    if (segment === '.' || segment === '..' || /[/\\]/.test(segment)) return true
  }
  return false
}
