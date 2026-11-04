import { describe, expect, it } from 'vitest'
import { ApiError } from '~/utils/api'
import {
  canConfirm,
  confirmErrorKind,
  deadlineState,
  deliverFailure,
  hasTerms,
  isDelivered,
  mergeMessages,
  msUntilNextTick,
  sendErrorKind,
  trackProgress,
  type ChatMessage,
} from '~/utils/order'
import { message, order } from '../support/orders'

const DEADLINE = Date.parse('2026-11-05T12:00:00Z')
const apiError = (status: number, code: string, message = `backend says ${code}`) =>
  new ApiError(status, code, message, { code, message })

describe('deadlineState', () => {
  it.each([
    { offset: -3 * 86_400_000, expected: { overdue: false, days: 3, clock: '00:00:00' } },
    { offset: -1500, expected: { overdue: false, days: 0, clock: '00:00:02' } },
    { offset: -1, expected: { overdue: false, days: 0, clock: '00:00:01' } },
    { offset: 0, expected: { overdue: false, days: 0, clock: '00:00:00' } },
    // Like the backend's grading, one millisecond late already counts as a late second.
    { offset: 1, expected: { overdue: true, days: 0, clock: '00:00:01' } },
    { offset: 90 * 60_000, expected: { overdue: true, days: 0, clock: '01:30:00' } },
  ])('is $expected at deadline $offset ms', ({ offset, expected }) => {
    expect(deadlineState(DEADLINE, DEADLINE + offset)).toEqual(expected)
  })
})

describe('msUntilNextTick', () => {
  it.each([
    { remaining: 1500, delay: 501 },
    { remaining: 999, delay: 1000 },
    { remaining: 1000, delay: 1 },
    { remaining: 0, delay: 1 },
    { remaining: -1, delay: 1000 },
    { remaining: -1000, delay: 1 },
  ])('ticks just after the displayed second changes ($remaining ms left)', ({ remaining, delay }) => {
    expect(msUntilNextTick(DEADLINE, DEADLINE - remaining)).toBe(delay)
  })
})

describe('terms', () => {
  it('needs price, deadline and scope', () => {
    expect(hasTerms(order({ status: 'agreed' }))).toBe(true)
    expect(hasTerms(order({ agreed_price_cents: null }))).toBe(false)
    expect(hasTerms(order({ agreed_deadline_days: null }))).toBe(false)
    expect(hasTerms(order({ agreed_scope: '  ' }))).toBe(false)
  })

  it.each([
    ['applied', false],
    ['negotiating', false],
    ['agreed', true],
    ['in_progress', false],
    ['failed', false],
  ] as const)('can confirm an order that is %s: %s', (status, expected) => {
    expect(canConfirm(order({ status }))).toBe(expected)
  })
})

describe('messages', () => {
  const NOW = Date.parse('2026-11-02T10:00:00Z')

  it('treats a message as delivered once its time has come', () => {
    expect(isDelivered(message({ deliver_at: '2026-11-02T09:59:00Z' }), NOW)).toBe(true)
    expect(isDelivered(message({ role: 'client', deliver_at: '2026-11-02T10:05:00Z' }), NOW)).toBe(
      false,
    )
  })

  it('tolerates a slightly slow local clock', () => {
    expect(isDelivered(message({ role: 'client', deliver_at: '2026-11-02T10:00:30Z' }), NOW)).toBe(
      true,
    )
  })

  it('always shows the user their own messages', () => {
    expect(isDelivered(message({ role: 'user', deliver_at: '2026-11-02T10:05:00Z' }), NOW)).toBe(
      true,
    )
  })

  it('merges by id, keeps the newest copy and sorts by delivery time', () => {
    const first = message({ id: 'a', deliver_at: '2026-11-02T09:00:00Z', content: 'old' })
    const second = message({ id: 'b', deliver_at: '2026-11-02T09:10:00Z' })
    const sent = message({ id: 'c', deliver_at: '2026-11-02T09:20:00Z' })
    const current: ChatMessage[] = [first, sent]

    const merged = mergeMessages(current, [{ ...first, content: 'new' }, second, second])

    expect(merged.map((item) => item.id)).toEqual(['a', 'b', 'c'])
    expect(merged[0]!.content).toBe('new')
  })
})

describe('error kinds', () => {
  it.each([
    ['ORDER_TERMS_NOT_AGREED', 'notAgreed'],
    ['ORDER_INVALID_TRANSITION', 'changed'],
    ['ORDER_NOT_FOUND', 'notFound'],
    ['NETWORK_ERROR', 'network'],
    ['HTTP_500', 'unknown'],
  ])('confirm %s -> %s', (code, kind) => {
    expect(confirmErrorKind(apiError(409, code))).toBe(kind)
  })

  it.each([
    ['CHAT_CLOSED', 'closed'],
    ['CHAT_LIMIT_REACHED', 'limit'],
    ['CHAT_MESSAGE_INVALID', 'invalid'],
    ['VALIDATION_ERROR', 'invalid'],
    ['NETWORK_ERROR', 'network'],
    ['HTTP_502', 'unknown'],
  ])('send %s -> %s', (code, kind) => {
    expect(sendErrorKind(apiError(409, code))).toBe(kind)
  })

  it.each([
    ['UNSAFE_URL', { kind: 'unsafeUrl', field: 'url', stale: false }],
    ['DELIVERY_INVALID_REPO_URL', { kind: 'repo', field: 'repo', stale: false }],
    ['DELIVERY_DECLARED_STACK_INVALID', { kind: 'stack', field: 'stack', stale: false }],
    ['DELIVERY_NOT_ALLOWED', { kind: 'notAllowed', field: null, stale: true }],
    ['DELIVERY_WINDOW_CLOSED', { kind: 'windowClosed', field: null, stale: true }],
    ['ORDER_NOT_FOUND', { kind: 'notFound', field: null, stale: true }],
    ['NETWORK_ERROR', { kind: 'network', field: null, stale: false }],
  ])('deliver %s maps onto its field and message', (code, expected) => {
    expect(deliverFailure(apiError(422, code))).toEqual({ ...expected, apiMessage: null })
  })

  it('falls back to the API message for a code it does not know', () => {
    expect(deliverFailure(apiError(422, 'DELIVERY_SOMETHING_NEW', '  Try a shorter URL  '))).toEqual(
      { kind: 'api', field: null, stale: false, apiMessage: 'Try a shorter URL' },
    )
  })

  it('caps a long API message and ignores errors without one', () => {
    const long = deliverFailure(apiError(422, 'NEW_CODE', 'x'.repeat(1000)))
    expect(long.apiMessage).toHaveLength(300)
    expect(deliverFailure(new ApiError(500, 'HTTP_500', 'Request failed with status 500'))).toEqual(
      { kind: 'unknown', field: null, stale: false, apiMessage: null },
    )
    const internal = new ApiError(500, 'INTERNAL_ERROR', 'Something went wrong on our side', {
      code: 'INTERNAL_ERROR',
      message: 'Something went wrong on our side',
    })
    expect(deliverFailure(internal)).toEqual({
      kind: 'unknown',
      field: null,
      stale: false,
      apiMessage: null,
    })
    expect(deliverFailure(new ApiError(422, 'VALIDATION_ERROR', 'Invalid request', []))).toEqual({
      kind: 'invalid',
      field: null,
      stale: false,
      apiMessage: null,
    })
    expect(deliverFailure(new Error('boom')).kind).toBe('unknown')
  })
})

describe('trackProgress', () => {
  it.each([
    ['applied', 0, null],
    ['negotiating', 1, null],
    ['agreed', 2, null],
    ['in_progress', 3, null],
    ['delivered', 4, null],
    ['reviewed', 5, null],
  ] as const)('places a %s order on step %i', (status, reached, outcome) => {
    expect(trackProgress(order({ status }))).toEqual({ reached, outcome })
  })

  it('places a closed order on the last step it reached', () => {
    const lost = order({
      status: 'failed',
      fail_reason: 'lost_to_competitor',
      agreed_price_cents: null,
      agreed_deadline_days: null,
      agreed_scope: null,
    })
    expect(trackProgress(lost)).toEqual({ reached: 0, outcome: 'failed' })
    expect(
      trackProgress(order({ status: 'expired', deadline_at: '2026-11-05T12:00:00Z' })),
    ).toEqual({ reached: 3, outcome: 'expired' })
    expect(
      trackProgress(
        order({
          status: 'failed',
          fail_reason: 'stack_mismatch',
          deadline_at: '2026-11-05T12:00:00Z',
          delivered_at: '2026-11-05T10:00:00Z',
        }),
      ),
    ).toEqual({ reached: 4, outcome: 'failed' })
  })
})
