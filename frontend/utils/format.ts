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
