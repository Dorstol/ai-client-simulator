export interface PollerOptions {
  /** One poll. It must honour `signal`; a rejection counts as a failure. */
  run: (signal: AbortSignal) => Promise<void>
  intervalMs: number
  /** Ceiling for the doubling delay after consecutive failures. */
  maxBackoffMs: number
  /** A run still pending after this long is aborted and counted as a failure. */
  timeoutMs: number
  isHidden?: () => boolean
  /** Subscribes to visibility changes; returns the unsubscribe function. */
  onVisibilityChange?: (listener: () => void) => () => void
  /** Errors after which polling stops for good (the resource is gone, the session ended). */
  isFatal?: (error: unknown) => boolean
  /** Called for every failed run, a fatal one included (before polling stops). */
  onError?: (error: unknown, consecutiveFailures: number) => void
}

export interface Poller {
  start(): void
  stop(): void
  /** Poll now; when a poll is pending, poll again right after it instead of overlapping. */
  refresh(): void
  readonly running: boolean
}

interface Attempt {
  controller: AbortController
  cancelled: boolean
}

/**
 * Polls with one request at a time: the next run is scheduled only after the previous one has
 * settled. Pauses while the page is hidden and backs off exponentially while runs fail.
 */
export function createPoller(options: PollerOptions): Poller {
  let running = false
  let attempt: Attempt | null = null
  let again = false
  let failures = 0
  let timer: ReturnType<typeof setTimeout> | undefined
  let unsubscribe: (() => void) | null = null

  const hidden = (): boolean => options.isHidden?.() ?? false

  function nextDelay(): number {
    if (failures === 0) return options.intervalMs
    return Math.min(options.intervalMs * 2 ** failures, options.maxBackoffMs)
  }

  function clearTimer(): void {
    clearTimeout(timer)
    timer = undefined
  }

  function schedule(): void {
    clearTimer()
    if (!running || hidden()) return
    timer = setTimeout(() => void tick(), nextDelay())
  }

  async function tick(): Promise<void> {
    if (!running || hidden()) return
    if (attempt) {
      again = true
      return
    }
    clearTimer()
    again = false
    const current: Attempt = { controller: new AbortController(), cancelled: false }
    attempt = current
    const deadline = setTimeout(
      () => current.controller.abort(new DOMException('Poll timed out', 'TimeoutError')),
      options.timeoutMs,
    )
    let failed: unknown = null
    let succeeded = false
    try {
      await options.run(current.controller.signal)
      succeeded = true
    } catch (error) {
      failed = error
    } finally {
      clearTimeout(deadline)
    }
    // stop() abandoned this attempt; a newer one may already be running.
    if (current.cancelled) return
    attempt = null
    if (succeeded) {
      failures = 0
    } else {
      failures += 1
      options.onError?.(failed, failures)
      if (options.isFatal?.(failed)) {
        stop()
        return
      }
    }
    if (again) void tick()
    else schedule()
  }

  // Hiding needs no work: a timer that fires while hidden finds the page hidden and stops there.
  function onVisibility(): void {
    if (running && !hidden() && !attempt) void tick()
  }

  function start(): void {
    if (running) return
    running = true
    failures = 0
    unsubscribe = options.onVisibilityChange?.(onVisibility) ?? null
    void tick()
  }

  function stop(): void {
    running = false
    again = false
    clearTimer()
    if (attempt) {
      attempt.cancelled = true
      attempt.controller.abort()
      attempt = null
    }
    unsubscribe?.()
    unsubscribe = null
  }

  function refresh(): void {
    void tick()
  }

  return {
    start,
    stop,
    refresh,
    get running() {
      return running
    },
  }
}
