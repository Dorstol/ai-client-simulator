import type { MaybeRefOrGetter } from 'vue'
import { difficultyKey, type FeedItem } from '~/utils/feed'
import { describeMoment, formatMoney, formatRelativeTime } from '~/utils/format'

/** Localized text for one feed item, shared by the feed row and the order panel. */
export function useFeedItemText(item: MaybeRefOrGetter<FeedItem>, now: MaybeRefOrGetter<number>) {
  const { t, localeProperties } = useI18n()
  const language = computed(() => localeProperties.value.language ?? 'en-US')
  const current = computed(() => toValue(item))
  const market = computed(() => current.value.competition)
  const money = (cents: number): string => formatMoney(cents, language.value)

  const difficulty = computed(() => difficultyKey(current.value.difficulty))

  const budget = computed(() => {
    const { budget_min_cents: min, budget_max_cents: max } = current.value
    return min === max ? money(min) : t('feed.row.budgetRange', { min: money(min), max: money(max) })
  })

  const deadline = computed(() => {
    const days = current.value.deadline_days
    return t('feed.row.deadlineDays', { count: days }, days)
  })

  const responses = computed(() => {
    const count = market.value.response_count
    return t('feed.row.responses', { count }, count)
  })

  const lowestBid = computed(() =>
    t('feed.row.lowestBid', { amount: money(market.value.lowest_bid_cents) }),
  )

  const viewing = computed(() => {
    const count = market.value.viewers_now
    return count > 0 ? t('feed.row.viewing', { count }, count) : null
  })

  const online = computed(() => (market.value.client_online ? t('feed.row.online') : null))

  const waiting = computed(() => {
    const until = market.value.client_waiting_until
    if (!until) return null
    const moment = describeMoment(new Date(until), new Date(toValue(now)), language.value)
    return moment.day === null
      ? t('feed.row.waitsToday', { time: moment.time })
      : t('feed.row.waitsDay', { day: moment.day, time: moment.time })
  })

  const posted = computed(() =>
    t('feed.row.posted', {
      time: formatRelativeTime(
        new Date(current.value.posted_at),
        new Date(toValue(now)),
        language.value,
      ),
    }),
  )

  return { difficulty, budget, deadline, responses, lowestBid, viewing, online, waiting, posted }
}
