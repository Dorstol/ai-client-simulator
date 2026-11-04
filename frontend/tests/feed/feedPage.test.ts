// @vitest-environment nuxt
import { mockNuxtImport, mountSuspended, registerEndpoint } from '@nuxt/test-utils/runtime'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import FeedPage from '~/pages/feed.vue'
import type { FeedItem } from '~/utils/feed'
import { FEED_VIEW_KEY } from '~/utils/viewMode'
import { feedItem } from '../support/feedItems'
import { hardcodedAttributes, leftoverText, markerMessages, readLocale } from '../support/markers'

mockNuxtImport('navigateTo', (original) => vi.fn(original))

const json = (status: number, body: unknown): Response =>
  new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })

const error = (status: number, code: string): Response =>
  json(status, { detail: { code, message: `backend says ${code}` } })

const ORDER_ID = '9c4f7e2a-51d3-4b8e-a0f6-1d2c3b4a5e60'

const server = {
  feed: (_query: Record<string, string>): Response => json(200, [feedItem()]),
  apply: (): Response => json(201, { id: ORDER_ID }),
  subscription: (): Response => json(200, { limit: 3, used: 3 }),
  feedQueries: [] as Record<string, string>[],
  applyBodies: [] as unknown[],
}

registerEndpoint('/api/v1/feed', {
  method: 'GET',
  handler: (event) => {
    const query = Object.fromEntries(new URL(event.path, 'http://test').searchParams)
    server.feedQueries.push(query)
    return server.feed(query)
  },
})

registerEndpoint('/api/v1/orders', {
  method: 'POST',
  handler: async (event) => {
    server.applyBodies.push(await event.web?.request?.json())
    return server.apply()
  },
})

registerEndpoint('/api/v1/subscription', { method: 'GET', handler: () => server.subscription() })

function items(count: number, offset = 0): FeedItem[] {
  return Array.from({ length: count }, (_, index) =>
    feedItem({
      library_order_id: `00000000-0000-4000-8000-${String(offset + index).padStart(12, '0')}`,
      title: `Order ${offset + index}`,
    }),
  )
}

async function mountFeed(route = '/en/feed') {
  const page = await mountSuspended(FeedPage, { route })
  await vi.waitFor(() => expect(page.find('.feed__status').exists()).toBe(false))
  vi.mocked(navigateTo).mockClear()
  return page
}

beforeEach(() => {
  Object.assign(server, {
    feed: () => json(200, [feedItem()]),
    apply: () => json(201, { id: ORDER_ID }),
    subscription: () => json(200, { limit: 3, used: 3 }),
    feedQueries: [],
    applyBodies: [],
  })
  localStorage.clear()
  localStorage.setItem('access_token', 'access-1')
  localStorage.setItem('refresh_token', 'refresh-1')
})

afterEach(() => {
  vi.restoreAllMocks()
  localStorage.clear()
  useNuxtApp().$i18n.setLocaleMessage('en', readLocale('en'))
})

describe('feed page', () => {
  it('requests the feed with the filters from the page URL', async () => {
    const page = await mountFeed(
      '/en/feed?stacks=html,css&budget_from=50&budget_to=200&deadline=7&difficulty=easy',
    )

    expect(server.feedQueries).toEqual([
      {
        stacks: 'html,css',
        budget_min: '5000',
        budget_max: '20000',
        max_deadline_days: '7',
        difficulty: 'easy',
        limit: '20',
        offset: '0',
      },
    ])
    expect(page.findAll('.feed-row')).toHaveLength(1)
    expect(page.get('.feed__count').text()).toBe('1 order')
  })

  it('writes a changed filter to the URL and fetches again with it', async () => {
    const page = await mountFeed()

    await page.get('input[name="difficulty"][value="medium"]').setValue(true)

    await vi.waitFor(() =>
      expect(useRouter().currentRoute.value.query).toEqual({ difficulty: 'medium' }),
    )
    await vi.waitFor(() =>
      expect(server.feedQueries.at(-1)).toEqual({ difficulty: 'medium', limit: '20', offset: '0' }),
    )
  })

  it('offers the stacks seen in the feed as filter chips', async () => {
    const page = await mountFeed()

    expect(page.findAll('.filters__stack').map((chip) => chip.text())).toEqual([
      'css',
      'html',
      'javascript',
    ])
  })

  it('starts in the list view and remembers the cards view across visits', async () => {
    const page = await mountFeed()
    expect(page.get('.feed__results').classes()).toContain('feed__results--list')

    await page.get('input[name="feed-view"][value="cards"]').setValue(true)

    expect(page.get('.feed__results').classes()).toContain('feed__results--cards')
    expect(page.get('.feed-row').classes()).toContain('feed-row--card')
    expect(localStorage.getItem(FEED_VIEW_KEY)).toBe('cards')

    const again = await mountFeed()
    await vi.waitFor(() =>
      expect(again.get('.feed__results').classes()).toContain('feed__results--cards'),
    )
  })

  it('still switches views when storage throws', async () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new DOMException('blocked', 'SecurityError')
    })
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new DOMException('blocked', 'SecurityError')
    })
    const page = await mountFeed()
    expect(page.get('.feed__results').classes()).toContain('feed__results--list')

    await page.get('input[name="feed-view"][value="cards"]').setValue(true)

    expect(page.get('.feed__results').classes()).toContain('feed__results--cards')
  })

  it('shows a retryable error when the feed does not load', async () => {
    server.feed = () => error(503, 'HTTP_503')
    const page = await mountFeed()

    expect(page.get('[role="alert"]').text()).toContain("The feed didn't load")
    expect(page.find('.empty-feed').exists()).toBe(false)

    server.feed = () => json(200, [feedItem()])
    await page.get('.feed__retry').trigger('click')

    await vi.waitFor(() => expect(page.findAll('.feed-row')).toHaveLength(1))
    expect(page.find('[role="alert"]').exists()).toBe(false)
  })

  it('loads the next page on request and appends it', async () => {
    server.feed = (query) => json(200, query.offset === '0' ? items(20) : items(3, 20))
    const page = await mountFeed()
    expect(page.findAll('.feed-row')).toHaveLength(20)

    await page.get('.feed__more').trigger('click')

    await vi.waitFor(() => expect(page.findAll('.feed-row')).toHaveLength(23))
    expect(server.feedQueries.at(-1)).toMatchObject({ limit: '20', offset: '20' })
    expect(page.find('.feed__more').exists()).toBe(false)
  })

  it('hides "show more" when the page came back short', async () => {
    const page = await mountFeed()

    expect(page.find('.feed__more').exists()).toBe(false)
  })
})

describe('order panel and apply', () => {
  async function openFirstOrder() {
    const page = await mountFeed()
    await page.get('.feed-row__open').trigger('click')
    return page
  }

  it('opens the order with its terms and an apply action', async () => {
    const page = await openFirstOrder()

    const panel = page.get('.order-detail')
    expect(panel.get('h2').text()).toBe(feedItem().title)
    expect(panel.text()).toContain(feedItem().description)
    expect(panel.get('.order-detail__apply').text()).toBe('Apply')
  })

  it('shows the full brief before applying, not just its first sentence', async () => {
    const page = await openFirstOrder()

    const brief = page.get('.order-detail__brief')
    expect(brief.text()).toContain('The owner checks it on her phone first.')
    expect(brief.text()).toBe(feedItem().brief)
    expect(page.get('.order-detail').text()).toContain(
      "This is the client's full brief. Anything unclear? Ask in the chat after you apply.",
    )
  })

  it.each([
    ['/en/feed', `/en/orders/${ORDER_ID}`, 'orders-id___en'],
    ['/ru/feed', `/ru/orders/${ORDER_ID}`, 'orders-id___ru'],
  ])('applies from %s and goes to the localized order page', async (feed, target, routeName) => {
    const page = await mountFeed(feed)
    await page.get('.feed-row__open').trigger('click')
    vi.mocked(navigateTo).mockImplementationOnce(() => Promise.resolve())

    await page.get('.order-detail__apply').trigger('click')

    await vi.waitFor(() => expect(navigateTo).toHaveBeenCalledWith(target))
    expect(server.applyBodies).toEqual([{ library_order_id: feedItem().library_order_id }])
    // The link must land on the order room page, not on a path the router cannot match.
    const resolved = useRouter().resolve(target)
    expect(resolved.name).toBe(routeName)
    expect(resolved.params).toEqual({ id: ORDER_ID })
  })

  it.each([
    [409, 'ORDER_ALREADY_TAKEN', "You've already applied to this order."],
    [
      409,
      'ORDER_PARALLEL_LIMIT_REACHED',
      "You're at the limit of orders in progress at once. Finish one, then apply.",
    ],
    [409, 'ORDER_LIBRARY_UNAVAILABLE', 'This order is no longer available.'],
    [500, 'HTTP_500', "The application didn't go through. Try again in a moment."],
  ])('explains a %i %s in the interface language', async (status, code, message) => {
    server.apply = () => error(status, code)
    const page = await openFirstOrder()

    await page.get('.order-detail__apply').trigger('click')

    await vi.waitFor(() => expect(page.find('.order-detail__error').exists()).toBe(true))
    expect(page.get('.order-detail__error').attributes('role')).toBe('alert')
    expect(page.get('.order-detail__error').text()).toContain(message)
    expect(page.get('.order-detail__error').text()).not.toContain('backend says')
    expect(navigateTo).not.toHaveBeenCalled()
  })

  it('links to the profile when applying needs one', async () => {
    server.apply = () => error(409, 'ORDER_PROFILE_REQUIRED')
    const page = await openFirstOrder()

    await page.get('.order-detail__apply').trigger('click')

    await vi.waitFor(() => expect(page.find('.order-detail__error').exists()).toBe(true))
    const error_ = page.get('.order-detail__error')
    expect(error_.text()).toContain('Set up your profile before applying.')
    expect(error_.get('a').attributes('href')).toBe('/en/profile')
  })

  it('states the monthly limit when the quota is used up', async () => {
    server.apply = () => error(403, 'QUOTA_EXCEEDED')
    const page = await openFirstOrder()

    await page.get('.order-detail__apply').trigger('click')

    await vi.waitFor(() =>
      expect(page.find('.order-detail__error').text()).toBe(
        'Monthly application limit reached: 3 of 3 used.',
      ),
    )
  })

  it('still explains the quota when the plan cannot be loaded', async () => {
    server.apply = () => error(403, 'QUOTA_EXCEEDED')
    server.subscription = () => error(503, 'HTTP_503')
    const page = await openFirstOrder()

    await page.get('.order-detail__apply').trigger('click')

    await vi.waitFor(() =>
      expect(page.find('.order-detail__error').text()).toBe(
        "You've used every application on your plan this month.",
      ),
    )
  })

  it('refreshes the feed after closing an order that is gone', async () => {
    server.apply = () => error(409, 'ORDER_ALREADY_TAKEN')
    const page = await openFirstOrder()
    await page.get('.order-detail__apply').trigger('click')
    await vi.waitFor(() => expect(page.find('.order-detail__error').exists()).toBe(true))
    server.feed = () => json(200, [])

    await page.get('.order-detail__close').trigger('click')

    await vi.waitFor(() => expect(page.find('.empty-feed').exists()).toBe(true))
    expect(page.find('.order-detail').exists()).toBe(false)
  })
})

describe('feed page text', () => {
  it('has no hardcoded text in the list, the filters or the order panel', async () => {
    useNuxtApp().$i18n.setLocaleMessage('en', markerMessages(readLocale('en')))
    server.apply = () => error(409, 'ORDER_PROFILE_REQUIRED')
    const item = feedItem()
    // Data values, plus the currency symbol that Intl puts next to the budget inputs.
    const data = [item.title, item.brief, item.description, ...item.stacks, '$']
    const page = await mountFeed()
    await page.get('.feed-row__open').trigger('click')
    await page.get('.order-detail__apply').trigger('click')
    await vi.waitFor(() => expect(page.find('.order-detail__error').exists()).toBe(true))

    expect(page.text()).toContain('⟦feed.apply.errors.profileLink⟧')
    expect(page.text()).toContain('⟦feed.columns.market⟧')
    expect(leftoverText(page.text(), data)).toBe('')
    expect(hardcodedAttributes(page.element, data)).toEqual([])
  })
})
