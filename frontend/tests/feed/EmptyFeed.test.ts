// @vitest-environment nuxt
import { mountSuspended, registerEndpoint } from '@nuxt/test-utils/runtime'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import EmptyFeed from '~/components/feed/EmptyFeed.vue'
import FeedPage from '~/pages/feed.vue'
import { leftoverText, markerMessages, readLocale } from '../support/markers'

const json = (status: number, body: unknown): Response =>
  new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })

let feedResponse: () => Response = () => json(200, [])
const feedQueries: Record<string, string>[] = []

registerEndpoint('/api/v1/feed', {
  method: 'GET',
  handler: (event) => {
    feedQueries.push(Object.fromEntries(new URL(event.path, 'http://test').searchParams))
    return feedResponse()
  },
})

beforeEach(() => {
  feedResponse = () => json(200, [])
  feedQueries.length = 0
  localStorage.setItem('access_token', 'access-1')
  localStorage.setItem('refresh_token', 'refresh-1')
})

afterEach(() => {
  localStorage.clear()
  useNuxtApp().$i18n.setLocaleMessage('en', readLocale('en'))
})

describe('EmptyFeed', () => {
  it('EmptyFeed renders when the feed is []', async () => {
    const page = await mountSuspended(FeedPage, { route: '/en/feed' })

    await vi.waitFor(() => expect(page.find('.empty-feed').exists()).toBe(true))
    expect(page.find('.feed-row').exists()).toBe(false)
    expect(page.find('[role="alert"]').exists()).toBe(false)
    expect(page.get('.empty-feed').text()).toContain('No new orders for your profile right now')
    expect(page.get('.empty-feed a').attributes('href')).toBe('/en/profile')
  })

  it('offers to clear the filters when filters emptied the feed', async () => {
    const page = await mountSuspended(FeedPage, { route: '/en/feed?difficulty=medium&deadline=3' })
    await vi.waitFor(() => expect(page.find('.empty-feed').exists()).toBe(true))

    expect(page.get('.empty-feed').text()).toContain('No orders match these filters')
    await page.get('.empty-feed button').trigger('click')

    await vi.waitFor(() => expect(useRouter().currentRoute.value.fullPath).toBe('/en/feed'))
    await vi.waitFor(() => expect(feedQueries.at(-1)).toEqual({ limit: '20', offset: '0' }))
  })

  it('asks for a profile when the backend says the feed needs one, instead of an error', async () => {
    feedResponse = () =>
      json(409, {
        detail: { code: 'FEED_PROFILE_REQUIRED', message: 'Create a profile to see the feed' },
      })
    const page = await mountSuspended(FeedPage, { route: '/en/feed' })

    await vi.waitFor(() => expect(page.find('.empty-feed').exists()).toBe(true))
    expect(page.get('.empty-feed').text()).toContain('Set up your profile to get orders')
    expect(page.get('.empty-feed a').attributes('href')).toBe('/en/profile')
    expect(page.find('[role="alert"]').exists()).toBe(false)
  })

  it.each([
    ['no-profile', 'a', 'Set up profile'],
    ['exhausted', 'a', 'Edit profile'],
    ['filtered', 'button', 'Clear filters'],
  ] as const)('gives the %s state a call to action', async (reason, tag, label) => {
    const empty = await mountSuspended(EmptyFeed, { props: { reason }, route: '/en/feed' })

    expect(empty.get(`${tag}.empty-feed__cta`).text()).toBe(label)
    if (tag === 'a') expect(empty.get('a').attributes('href')).toBe('/en/profile')
  })

  it('emits reset from the filtered state', async () => {
    const empty = await mountSuspended(EmptyFeed, { props: { reason: 'filtered' } })

    await empty.get('button').trigger('click')

    expect(empty.emitted('reset')).toHaveLength(1)
  })

  it('has no hardcoded text', async () => {
    useNuxtApp().$i18n.setLocaleMessage('en', markerMessages(readLocale('en')))

    for (const reason of ['no-profile', 'filtered', 'exhausted'] as const) {
      const empty = await mountSuspended(EmptyFeed, { props: { reason } })

      expect(empty.text()).toContain('⟦feed.empty.')
      expect(leftoverText(empty.text(), [])).toBe('')
    }
  })
})
