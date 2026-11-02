import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPoller, type PollerOptions } from '~/utils/poller'

const INTERVAL = 5_000

interface Deferred {
  resolve: () => void
  reject: (error: unknown) => void
  signal: AbortSignal
}

/** A `run` whose calls stay pending until the test settles them. */
function controlledRun() {
  const calls: Deferred[] = []
  const run = vi.fn(
    (signal: AbortSignal) =>
      new Promise<void>((resolve, reject) => {
        calls.push({ resolve, reject, signal })
      }),
  )
  return { run, calls }
}

function visibility(initiallyHidden = false) {
  let hidden = initiallyHidden
  const listeners = new Set<() => void>()
  return {
    isHidden: () => hidden,
    onVisibilityChange: (listener: () => void) => {
      listeners.add(listener)
      return () => listeners.delete(listener)
    },
    set(next: boolean) {
      hidden = next
      for (const listener of listeners) listener()
    },
    listeners,
  }
}

function poller(overrides: Partial<PollerOptions> & Pick<PollerOptions, 'run'>) {
  return createPoller({ intervalMs: INTERVAL, maxBackoffMs: 40_000, timeoutMs: 15_000, ...overrides })
}

beforeEach(() => {
  vi.useFakeTimers()
})

afterEach(() => {
  vi.useRealTimers()
})

describe('createPoller', () => {
  it('runs at once on start and then every interval after the previous run finished', async () => {
    const run = vi.fn(() => Promise.resolve())
    const subject = poller({ run })

    subject.start()
    await vi.advanceTimersByTimeAsync(0)
    expect(run).toHaveBeenCalledTimes(1)

    await vi.advanceTimersByTimeAsync(INTERVAL - 1)
    expect(run).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(1)
    expect(run).toHaveBeenCalledTimes(2)
    await vi.advanceTimersByTimeAsync(INTERVAL)
    expect(run).toHaveBeenCalledTimes(3)
    subject.stop()
  })

  it('never starts a run while the previous one is still pending', async () => {
    const { run, calls } = controlledRun()
    const subject = poller({ run })

    subject.start()
    await vi.advanceTimersByTimeAsync(3 * INTERVAL)
    expect(run).toHaveBeenCalledTimes(1)

    subject.refresh()
    await vi.advanceTimersByTimeAsync(0)
    expect(run).toHaveBeenCalledTimes(1)

    calls[0]!.resolve()
    // The refresh asked while busy runs right after, still one at a time.
    await vi.advanceTimersByTimeAsync(0)
    expect(run).toHaveBeenCalledTimes(2)
    calls[1]!.resolve()
    await vi.advanceTimersByTimeAsync(INTERVAL - 1)
    expect(run).toHaveBeenCalledTimes(2)
    await vi.advanceTimersByTimeAsync(1)
    expect(run).toHaveBeenCalledTimes(3)
    subject.stop()
  })

  it('backs off exponentially on errors, caps the delay and resets after a success', async () => {
    let fail = true
    const onError = vi.fn()
    const run = vi.fn(() => (fail ? Promise.reject(new Error('down')) : Promise.resolve()))
    const subject = poller({ run, onError })
    const callTimes: number[] = []
    run.mockImplementation(() => {
      callTimes.push(Date.now())
      return fail ? Promise.reject(new Error('down')) : Promise.resolve()
    })
    const start = Date.now()

    subject.start()
    await vi.advanceTimersByTimeAsync(10_000 + 20_000 + 40_000 + 40_000)
    expect(callTimes.map((time) => time - start)).toEqual([0, 10_000, 30_000, 70_000, 110_000])
    expect(onError).toHaveBeenLastCalledWith(expect.any(Error), 5)

    fail = false
    await vi.advanceTimersByTimeAsync(40_000)
    expect(callTimes).toHaveLength(6)
    await vi.advanceTimersByTimeAsync(INTERVAL)
    expect(callTimes).toHaveLength(7)
    subject.stop()
  })

  it('pauses while the page is hidden and catches up as soon as it is visible again', async () => {
    const run = vi.fn(() => Promise.resolve())
    const page = visibility()
    const subject = poller({ run, ...page })

    subject.start()
    await vi.advanceTimersByTimeAsync(0)
    expect(run).toHaveBeenCalledTimes(1)

    page.set(true)
    await vi.advanceTimersByTimeAsync(10 * INTERVAL)
    expect(run).toHaveBeenCalledTimes(1)

    page.set(false)
    await vi.advanceTimersByTimeAsync(0)
    expect(run).toHaveBeenCalledTimes(2)
    await vi.advanceTimersByTimeAsync(INTERVAL)
    expect(run).toHaveBeenCalledTimes(3)
    subject.stop()
  })

  it('waits for the page to become visible before the first run', async () => {
    const run = vi.fn(() => Promise.resolve())
    const page = visibility(true)
    const subject = poller({ run, ...page })

    subject.start()
    await vi.advanceTimersByTimeAsync(INTERVAL)
    expect(run).not.toHaveBeenCalled()

    page.set(false)
    await vi.advanceTimersByTimeAsync(0)
    expect(run).toHaveBeenCalledTimes(1)
    subject.stop()
  })

  it('stop aborts the pending run, cancels the timer and drops the visibility listener', async () => {
    const { run, calls } = controlledRun()
    const page = visibility()
    const subject = poller({ run, ...page })

    subject.start()
    await vi.advanceTimersByTimeAsync(0)
    subject.stop()

    expect(calls[0]!.signal.aborted).toBe(true)
    expect(page.listeners.size).toBe(0)
    calls[0]!.resolve()
    await vi.advanceTimersByTimeAsync(10 * INTERVAL)
    expect(run).toHaveBeenCalledTimes(1)
    expect(vi.getTimerCount()).toBe(0)
  })

  it('does not count a run cancelled by stop as a failure', async () => {
    const onError = vi.fn()
    const { run, calls } = controlledRun()
    const subject = poller({ run, onError })

    subject.start()
    await vi.advanceTimersByTimeAsync(0)
    subject.stop()
    calls[0]!.reject(new DOMException('aborted', 'AbortError'))
    await vi.advanceTimersByTimeAsync(0)

    expect(onError).not.toHaveBeenCalled()
  })

  it('aborts a run that hangs past the timeout and retries it as a failure', async () => {
    const onError = vi.fn()
    const { run, calls } = controlledRun()
    const subject = poller({ run, onError, timeoutMs: 15_000 })

    subject.start()
    await vi.advanceTimersByTimeAsync(15_000)
    expect(calls[0]!.signal.aborted).toBe(true)
    calls[0]!.reject(new DOMException('timed out', 'TimeoutError'))
    await vi.advanceTimersByTimeAsync(0)
    expect(onError).toHaveBeenCalledTimes(1)

    await vi.advanceTimersByTimeAsync(10_000)
    expect(run).toHaveBeenCalledTimes(2)
    subject.stop()
  })

  it('reports a fatal error and then stops for good', async () => {
    const gone = new Error('gone')
    const onError = vi.fn()
    const run = vi.fn(() => Promise.reject(gone))
    const subject = poller({ run, onError, isFatal: (error) => error === gone })

    subject.start()
    await vi.advanceTimersByTimeAsync(10 * INTERVAL)

    expect(run).toHaveBeenCalledTimes(1)
    expect(onError).toHaveBeenCalledExactlyOnceWith(gone, 1)
    expect(subject.running).toBe(false)
  })

  it('a restarted poller is not disturbed by the run it abandoned', async () => {
    const { run, calls } = controlledRun()
    const subject = poller({ run })

    subject.start()
    await vi.advanceTimersByTimeAsync(0)
    subject.stop()
    subject.start()
    await vi.advanceTimersByTimeAsync(0)
    expect(run).toHaveBeenCalledTimes(2)

    calls[0]!.resolve()
    calls[1]!.resolve()
    await vi.advanceTimersByTimeAsync(INTERVAL)
    expect(run).toHaveBeenCalledTimes(3)
    subject.stop()
  })
})
