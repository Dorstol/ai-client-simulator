import { describe, expect, it } from 'vitest'
import { describeMoment, formatMoney, formatRelativeTime, splitCountdown } from '~/utils/format'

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

describe('formatRelativeTime', () => {
  const NOW = new Date('2026-11-02T12:00:00Z')
  const ago = (ms: number): Date => new Date(NOW.getTime() - ms)
  const MINUTE = 60_000

  it.each([
    { ms: 10 * MINUTE, language: 'en-US', expected: '10 minutes ago' },
    { ms: 59 * MINUTE, language: 'en-US', expected: '59 minutes ago' },
    { ms: 3 * 60 * MINUTE, language: 'en-US', expected: '3 hours ago' },
    { ms: 26 * 60 * MINUTE, language: 'en-US', expected: 'yesterday' },
    { ms: 2 * 60 * MINUTE, language: 'ru-RU', expected: '2 часа назад' },
    { ms: 5 * 60 * MINUTE, language: 'es-ES', expected: 'hace 5 horas' },
  ])('says $expected for $ms ms ago in $language', ({ ms, language, expected }) => {
    expect(formatRelativeTime(ago(ms), NOW, language)).toBe(expected)
  })
})

describe('describeMoment', () => {
  const NOW = new Date('2026-11-02T10:00:00Z')
  const spaces = (value: string | null): string | null => value?.replace(/\s/g, ' ') ?? null

  it('gives only the time for a moment later today', () => {
    const moment = describeMoment(new Date('2026-11-02T18:00:00Z'), NOW, 'en-US', 'UTC')

    expect(moment.day).toBeNull()
    expect(spaces(moment.time)).toBe('6:00 PM')
  })

  it('names tomorrow in the interface language', () => {
    const target = new Date('2026-11-03T09:00:00Z')

    expect(describeMoment(target, NOW, 'en-US', 'UTC').day).toBe('tomorrow')
    expect(describeMoment(target, NOW, 'ru-RU', 'UTC')).toEqual({ day: 'завтра', time: '09:00' })
  })

  it('gives a short date for a moment further ahead', () => {
    expect(describeMoment(new Date('2026-11-04T09:00:00Z'), NOW, 'en-US', 'UTC').day).toBe('Nov 4')
  })

  it('compares calendar days in the given time zone', () => {
    const now = new Date('2026-11-02T22:00:00Z')
    const target = new Date('2026-11-03T02:00:00Z')

    expect(describeMoment(target, now, 'en-US', 'UTC').day).toBe('tomorrow')
    expect(describeMoment(target, now, 'en-US', 'America/New_York').day).toBeNull()
  })
})
