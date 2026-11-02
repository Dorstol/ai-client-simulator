import { describe, expect, it } from 'vitest'
import { ApiError } from '~/utils/api'
import { applyErrorKind } from '~/utils/feed'

describe('applyErrorKind', () => {
  it.each([
    [409, 'ORDER_PROFILE_REQUIRED', 'profileRequired'],
    [403, 'QUOTA_EXCEEDED', 'quotaExceeded'],
    [409, 'ORDER_ALREADY_TAKEN', 'alreadyTaken'],
    [409, 'ORDER_PARALLEL_LIMIT_REACHED', 'parallelLimit'],
    [409, 'ORDER_LIBRARY_UNAVAILABLE', 'unavailable'],
    [404, 'LIBRARY_ORDER_NOT_FOUND', 'unavailable'],
    [0, 'NETWORK_ERROR', 'network'],
    [500, 'HTTP_500', 'unknown'],
    [422, 'VALIDATION_ERROR', 'unknown'],
  ])('maps %i %s to %s', (status, code, kind) => {
    expect(applyErrorKind(new ApiError(status, code, 'backend message'))).toBe(kind)
  })

  it('treats anything that is not an ApiError as unknown', () => {
    expect(applyErrorKind(new TypeError('boom'))).toBe('unknown')
    expect(applyErrorKind('nope')).toBe('unknown')
  })
})
