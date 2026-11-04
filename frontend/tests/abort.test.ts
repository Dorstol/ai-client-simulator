import { afterEach, describe, expect, it, vi } from 'vitest'
import { withTimeout } from '~/utils/abort'

afterEach(() => {
  vi.restoreAllMocks()
})

describe('withTimeout', () => {
  it('leaves an unsignalled request to the fetch timeout', () => {
    expect(withTimeout(undefined, 50)).toBeUndefined()
  })

  it('aborts with a TimeoutError once the time is up', async () => {
    const caller = new AbortController()

    const signal = withTimeout(caller.signal, 20)

    expect(signal?.aborted).toBe(false)
    await vi.waitFor(() => expect(signal?.aborted).toBe(true))
    expect((signal?.reason as DOMException).name).toBe('TimeoutError')
    expect(caller.signal.aborted).toBe(false)
  })

  it('aborts as soon as the caller does', () => {
    const caller = new AbortController()
    const signal = withTimeout(caller.signal, 60_000)

    caller.abort(new DOMException('Navigated away', 'AbortError'))

    expect(signal?.aborted).toBe(true)
    expect((signal?.reason as DOMException).name).toBe('AbortError')
  })

  it('keeps the caller signal where AbortSignal.any is missing', () => {
    const original = AbortSignal.any
    Object.defineProperty(AbortSignal, 'any', { value: undefined, configurable: true })
    try {
      const caller = new AbortController()

      expect(withTimeout(caller.signal, 50)).toBe(caller.signal)
    } finally {
      Object.defineProperty(AbortSignal, 'any', { value: original, configurable: true })
    }
  })
})
