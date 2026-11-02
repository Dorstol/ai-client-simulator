// @vitest-environment nuxt
import { mountSuspended } from '@nuxt/test-utils/runtime'
import { afterEach, describe, expect, it, vi } from 'vitest'
import Countdown from '~/components/order/Countdown.vue'
import { hardcodedAttributes, leftoverText, markerMessages, readLocale } from '../support/markers'

const DEADLINE_AT = '2026-11-05T12:00:00.000Z'
const DEADLINE = Date.parse(DEADLINE_AT)

const mountAt = (now?: number) =>
  mountSuspended(Countdown, { props: now === undefined ? { deadlineAt: DEADLINE_AT } : { deadlineAt: DEADLINE_AT, now } })

afterEach(() => {
  vi.useRealTimers()
  useNuxtApp().$i18n.setLocaleMessage('en', readLocale('en'))
})

describe('Countdown', () => {
  it('Countdown switches to overdue exactly after deadline_at', async () => {
    const atDeadline = await mountAt(DEADLINE)
    const justAfter = await mountAt(DEADLINE + 1)

    expect(atDeadline.classes()).not.toContain('countdown--overdue')
    expect(atDeadline.get('.countdown__title').text()).toBe('Time left')
    expect(atDeadline.get('.countdown__value').text()).toBe('0d 00:00:00')

    expect(justAfter.classes()).toContain('countdown--overdue')
    expect(justAfter.get('.countdown__title').text()).toBe('Late by')
    expect(justAfter.get('.countdown__value').text()).toBe('0d 00:00:01')
    expect(justAfter.get('.countdown__note').text()).toContain('lowers the deadline score')
  })

  it('ticks on its own clock and turns overdue one millisecond after the deadline', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'Date'] })
    vi.setSystemTime(DEADLINE - 1500)
    const countdown = await mountAt()
    expect(countdown.get('.countdown__value').text()).toBe('0d 00:00:02')

    await vi.advanceTimersByTimeAsync(501)
    expect(countdown.get('.countdown__value').text()).toBe('0d 00:00:01')

    await vi.advanceTimersByTimeAsync(999)
    expect(Date.now()).toBe(DEADLINE)
    expect(countdown.classes()).not.toContain('countdown--overdue')

    await vi.advanceTimersByTimeAsync(1)
    expect(countdown.classes()).toContain('countdown--overdue')
    expect(countdown.get('.countdown__value').text()).toBe('0d 00:00:01')

    await vi.advanceTimersByTimeAsync(1000)
    expect(countdown.get('.countdown__value').text()).toBe('0d 00:00:02')
  })

  it('shows whole days and the clock', async () => {
    const countdown = await mountAt(DEADLINE - (2 * 86_400_000 + 3 * 3_600_000 + 4 * 60_000 + 5_000))

    expect(countdown.get('.countdown__value').text()).toBe('2d 03:04:05')
  })

  it('stops ticking when it unmounts', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'Date'] })
    vi.setSystemTime(DEADLINE - 60_000)
    const countdown = await mountAt()
    expect(vi.getTimerCount()).toBeGreaterThan(0)

    countdown.unmount()

    expect(vi.getTimerCount()).toBe(0)
  })

  it('keeps no timer when the time comes from outside', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'Date'] })
    await mountAt(DEADLINE - 60_000)

    expect(vi.getTimerCount()).toBe(0)
  })

  it('names the due date and announces itself as a timer', async () => {
    const countdown = await mountAt(DEADLINE - 3_600_000)

    expect(countdown.get('.countdown__value').attributes('role')).toBe('timer')
    expect(countdown.get('.countdown__due').text()).toMatch(/^Due Nov 5, 2026/)
    expect(countdown.get('time').attributes('datetime')).toBe(DEADLINE_AT)
  })

  it('has no hardcoded text', async () => {
    useNuxtApp().$i18n.setLocaleMessage('en', markerMessages(readLocale('en')))

    for (const now of [DEADLINE - 90_000, DEADLINE + 90_000]) {
      const countdown = await mountAt(now)
      expect(leftoverText(countdown.text(), [])).toBe('')
      expect(hardcodedAttributes(countdown.element, [])).toEqual([])
    }
  })
})
