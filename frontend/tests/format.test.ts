import { describe, expect, it } from 'vitest'
import { formatMoney, splitCountdown } from '~/utils/format'

describe('formatMoney', () => {
  it.each([
    { cents: 12000, language: 'en-US', expected: '$120' },
    { cents: 4550, language: 'en-US', expected: '$45.50' },
    { cents: 12000, language: 'pt-BR', expected: 'US$ 120' },
  ])('formats $cents cents for $language as $expected', ({ cents, language, expected }) => {
    expect(formatMoney(cents, language)).toBe(expected)
  })
})

describe('splitCountdown', () => {
  const DAY = 24 * 60 * 60 * 1000

  it.each([
    { ms: 3 * DAY, expected: { days: 3, clock: '00:00:00', overdue: false } },
    { ms: 3 * DAY - 1, expected: { days: 2, clock: '23:59:59', overdue: false } },
    { ms: 61_000, expected: { days: 0, clock: '00:01:01', overdue: false } },
    { ms: 0, expected: { days: 0, clock: '00:00:00', overdue: true } },
    { ms: -5_000, expected: { days: 0, clock: '00:00:00', overdue: true } },
  ])('splits $ms ms into days and a clock', ({ ms, expected }) => {
    expect(splitCountdown(ms)).toEqual(expected)
  })
})
