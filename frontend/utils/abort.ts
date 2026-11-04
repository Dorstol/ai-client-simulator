/**
 * Aborts `controller` after `ms` and returns a function that cancels the timer. `$fetch` drops its
 * own `timeout` whenever a request carries a signal, so signalled requests need this instead.
 */
export function abortAfter(controller: AbortController, ms: number): () => void {
  const timer = setTimeout(
    () => controller.abort(new DOMException('Request timed out', 'TimeoutError')),
    ms,
  )
  return () => clearTimeout(timer)
}

/**
 * The caller's signal combined with a timeout, for `$fetch`, which ignores its `timeout` option
 * when a signal is passed. Without a signal `$fetch`'s own timeout applies (undefined). Where
 * `AbortSignal.any`/`AbortSignal.timeout` are missing (browsers before 2024) the caller's signal is
 * returned unchanged.
 */
export function withTimeout(signal: AbortSignal | undefined, ms: number): AbortSignal | undefined {
  if (!signal) return undefined
  if (typeof AbortSignal.any !== 'function' || typeof AbortSignal.timeout !== 'function') {
    return signal
  }
  return AbortSignal.any([signal, AbortSignal.timeout(ms)])
}
