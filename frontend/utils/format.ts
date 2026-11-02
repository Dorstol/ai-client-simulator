export function formatMoney(cents: number, language: string, currency = 'USD'): string {
  const fractionDigits = cents % 100 === 0 ? 0 : 2
  return new Intl.NumberFormat(language, {
    style: 'currency',
    currency,
    minimumFractionDigits: fractionDigits,
    maximumFractionDigits: fractionDigits,
  }).format(cents / 100)
}

export interface Countdown {
  days: number
  clock: string
  overdue: boolean
}

export function splitCountdown(remainingMs: number): Countdown {
  const totalSeconds = Math.max(0, Math.floor(remainingMs / 1000))
  const days = Math.floor(totalSeconds / 86_400)
  const units = [
    Math.floor((totalSeconds % 86_400) / 3600),
    Math.floor((totalSeconds % 3600) / 60),
    totalSeconds % 60,
  ]
  return {
    days,
    clock: units.map((unit) => String(unit).padStart(2, '0')).join(':'),
    overdue: remainingMs <= 0,
  }
}

const MINUTE_MS = 60_000

/** "10 minutes ago", "3 hours ago", "yesterday", in the interface language. */
export function formatRelativeTime(target: Date, now: Date, language: string): string {
  const format = new Intl.RelativeTimeFormat(language, { numeric: 'auto' })
  const minutes = Math.max(0, Math.round((now.getTime() - target.getTime()) / MINUTE_MS))
  if (minutes < 60) return format.format(-minutes, 'minute')
  const hours = Math.floor(minutes / 60)
  if (hours < 24) return format.format(-hours, 'hour')
  return format.format(-Math.floor(hours / 24), 'day')
}

export interface Moment {
  /** null when the moment falls on today's date; otherwise "tomorrow" or a short date. */
  day: string | null
  time: string
}

function calendarDay(date: Date, timeZone: string | undefined): number {
  const parts = new Intl.DateTimeFormat('en-US', {
    timeZone,
    year: 'numeric',
    month: 'numeric',
    day: 'numeric',
  }).formatToParts(date)
  const part = (type: Intl.DateTimeFormatPartTypes): number =>
    Number(parts.find((entry) => entry.type === type)?.value)
  return Date.UTC(part('year'), part('month') - 1, part('day')) / (24 * 60 * MINUTE_MS)
}

/** Splits a future moment into a day word and a clock time; `timeZone` defaults to the viewer's. */
export function describeMoment(
  target: Date,
  now: Date,
  language: string,
  timeZone?: string,
): Moment {
  const time = new Intl.DateTimeFormat(language, { timeZone, timeStyle: 'short' }).format(target)
  const offset = calendarDay(target, timeZone) - calendarDay(now, timeZone)
  if (offset === 0) return { day: null, time }
  if (offset === 1) {
    const tomorrow = new Intl.RelativeTimeFormat(language, { numeric: 'auto' }).format(1, 'day')
    return { day: tomorrow, time }
  }
  const day = new Intl.DateTimeFormat(language, { timeZone, day: 'numeric', month: 'short' })
  return { day: day.format(target), time }
}
