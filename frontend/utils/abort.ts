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
