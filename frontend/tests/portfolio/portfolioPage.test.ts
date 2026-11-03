// @vitest-environment nuxt
import { mountSuspended, registerEndpoint } from '@nuxt/test-utils/runtime'
import { enableAutoUnmount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import PortfolioPage from '~/pages/portfolio.vue'
import type { Portfolio } from '~/utils/portfolio'
import { hardcodedAttributes, leftoverText, markerMessages, readLocale } from '../support/markers'
import { apiError, json } from '../support/orders'
import { CASE_ID, CASE_ORDER_ID, ownerCase, portfolio, SLUG } from '../support/portfolio'

const SECOND_ID = '7a8b9c0d-1e2f-4a3b-8c4d-5e6f7a8b9c0d'
const SECOND = ownerCase({
  id: SECOND_ID,
  order_id: '0f1e2d3c-4b5a-4968-8776-655443322110',
  title: 'Price list for a car wash',
  is_public: true,
})

const server = {
  get: (): Response => json(200, portfolio()),
  patch: (id: string, body: { is_public: boolean }): Response =>
    json(200, { ...(id === CASE_ID ? ownerCase() : SECOND), is_public: body.is_public }),
  gets: 0,
}

registerEndpoint('/api/v1/portfolio', {
  method: 'GET',
  handler: () => {
    server.gets += 1
    return server.get()
  },
})
for (const id of [CASE_ID, SECOND_ID]) {
  registerEndpoint(`/api/v1/portfolio/cases/${id}`, {
    method: 'PATCH',
    handler: async (event) =>
      server.patch(id, (await event.web?.request?.json()) as { is_public: boolean }),
  })
}

async function mountPortfolio(locale = 'en') {
  const page = await mountSuspended(PortfolioPage, { route: `/${locale}/portfolio` })
  await vi.waitFor(() => expect(page.find('.portfolio__status').exists()).toBe(false))
  return page
}

type Page = Awaited<ReturnType<typeof mountPortfolio>>

const titles = (page: Page): string[] => page.findAll('.case h3').map((title) => title.text())

enableAutoUnmount(afterEach)

beforeEach(() => {
  Object.assign(server, {
    get: () => json(200, portfolio()),
    patch: (id: string, body: { is_public: boolean }) =>
      json(200, { ...(id === CASE_ID ? ownerCase() : SECOND), is_public: body.is_public }),
    gets: 0,
  })
  localStorage.setItem('access_token', 'access-1')
  localStorage.setItem('refresh_token', 'refresh-1')
})

afterEach(() => {
  vi.restoreAllMocks()
  localStorage.clear()
  useNuxtApp().$i18n.setLocaleMessage('en', readLocale('en'))
})

describe('owner portfolio', () => {
  it('lists every case with its owner controls', async () => {
    server.get = () => json(200, portfolio({ is_public: true, cases: [SECOND, ownerCase()] }))
    const page = await mountPortfolio()

    expect(page.get('h1').text()).toBe('Your portfolio')
    expect(titles(page)).toEqual(['Price list for a car wash', 'Landing page for Sunrise Bakery'])
    expect(page.findAll('[role="switch"]').map((toggle) => toggle.attributes('aria-checked'))).toEqual(
      ['true', 'false'],
    )
    expect(page.findAll('.case__order').map((link) => link.attributes('href'))).toEqual([
      `/en/orders/${SECOND.order_id}`,
      `/en/orders/${CASE_ORDER_ID}`,
    ])
    expect(server.gets).toBe(1)
  })

  it('shows an empty state that leads to the order feed', async () => {
    server.get = () => json(200, { slug: null, is_public: false, cases: [] } satisfies Portfolio)
    const page = await mountPortfolio('ru')

    const empty = page.get('.portfolio__empty')
    expect(empty.get('h2').text()).toBe('Кейсов пока нет')
    expect(empty.get('a').attributes('href')).toBe('/ru/feed')
    expect(page.findAll('.case')).toHaveLength(0)
    expect(page.find('.share').exists()).toBe(false)
  })

  it('gives the address of the public page once it is open', async () => {
    server.get = () => json(200, portfolio({ is_public: true, cases: [SECOND, ownerCase()] }))
    const page = await mountPortfolio('es')

    const link = page.get('.share__link')
    expect(link.attributes('href')).toBe(`/es/p/${SLUG}`)
    expect(link.text()).toBe(`${window.location.origin}/es/p/${SLUG}`)
    expect(page.get('.share__count').text()).toBe('Publicados: 1 de 2')
  })

  it('says how the public page opens while it is still closed', async () => {
    const page = await mountPortfolio()

    expect(page.find('.share__link').exists()).toBe(false)
    expect(page.get('.share').text()).toContain(
      'Your public page opens when you publish your first case.',
    )
  })

  it('says an open page shows nothing while no case is published', async () => {
    server.get = () => json(200, portfolio({ is_public: true, cases: [ownerCase()] }))
    const page = await mountPortfolio()

    expect(page.get('.share__link').attributes('href')).toBe(`/en/p/${SLUG}`)
    expect(page.get('.share__count').text()).toBe(
      'No case is published, so the page shows none.',
    )
  })

  it('opens the public page when the first case is published', async () => {
    const page = await mountPortfolio()

    await page.get('[role="switch"]').trigger('click')

    await vi.waitFor(() => expect(page.find('.share__link').exists()).toBe(true))
    expect(page.get('[role="switch"]').attributes('aria-checked')).toBe('true')
    expect(page.get('.share__count').text()).toBe('Published: 1 of 1')
    expect(server.gets).toBe(1)
  })

  it('updates the count when a case is hidden', async () => {
    server.get = () => json(200, portfolio({ is_public: true, cases: [SECOND, ownerCase()] }))
    const page = await mountPortfolio()

    await page.findAll('[role="switch"]')[0]!.trigger('click')

    await vi.waitFor(() =>
      expect(page.get('.share__count').text()).toBe('No case is published, so the page shows none.'),
    )
    expect(page.findAll('[role="switch"]').map((toggle) => toggle.attributes('aria-checked'))).toEqual(
      ['false', 'false'],
    )
  })

  it('copies the public address', async () => {
    const writeText = vi.fn(async (_text: string) => {})
    vi.stubGlobal('navigator', { ...navigator, clipboard: { writeText } })
    server.get = () => json(200, portfolio({ is_public: true, cases: [SECOND] }))
    const page = await mountPortfolio()

    await page.get('.share__copy').trigger('click')

    await vi.waitFor(() => expect(page.get('.share__feedback').text()).toBe('Link copied'))
    expect(writeText).toHaveBeenCalledWith(`${window.location.origin}/en/p/${SLUG}`)
    vi.unstubAllGlobals()
  })

  it('says when the address could not be copied', async () => {
    const writeText = vi.fn(async (_text: string) => {
      throw new DOMException('denied', 'NotAllowedError')
    })
    vi.stubGlobal('navigator', { ...navigator, clipboard: { writeText } })
    server.get = () => json(200, portfolio({ is_public: true, cases: [SECOND] }))
    const page = await mountPortfolio()

    await page.get('.share__copy').trigger('click')

    await vi.waitFor(() =>
      expect(page.get('.share__feedback').text()).toBe(
        "Couldn't copy. Select the address and copy it by hand.",
      ),
    )
    vi.unstubAllGlobals()
  })

  it('reloads the list when a case turns out to be gone', async () => {
    server.patch = () => apiError(404, 'PORTFOLIO_CASE_NOT_FOUND')
    const page = await mountPortfolio()
    server.get = () => json(200, portfolio({ cases: [] }))

    await page.get('[role="switch"]').trigger('click')

    await vi.waitFor(() => expect(server.gets).toBe(2))
    await vi.waitFor(() => expect(page.find('.portfolio__empty').exists()).toBe(true))
  })

  it('offers a retry when the portfolio does not load', async () => {
    vi.spyOn(console, 'warn').mockImplementation(() => {})
    server.get = () => apiError(503, 'HTTP_503')
    const page = await mountPortfolio()

    expect(page.get('[role="alert"]').text()).toContain("Couldn't load your portfolio")
    server.get = () => json(200, portfolio())
    await page.get('.portfolio__retry').trigger('click')

    await vi.waitFor(() => expect(titles(page)).toEqual(['Landing page for Sunrise Bakery']))
    expect(server.gets).toBe(2)
  })

  it('needs a signed-in user', async () => {
    localStorage.clear()
    await navigateTo('/en')

    await navigateTo('/ru/portfolio')

    expect(useRouter().currentRoute.value.path).toBe('/ru/login')
    await navigateTo('/en')
  })
})

describe('owner portfolio in every interface language', () => {
  afterEach(async () => {
    await useNuxtApp().$i18n.setLocale('en')
  })

  it.each(['ru', 'en', 'es', 'pt'])('renders %s without a missing message', async (locale) => {
    server.get = () => json(200, portfolio({ is_public: true, cases: [SECOND, ownerCase()] }))
    const missing: unknown[] = []
    vi.spyOn(console, 'warn').mockImplementation((...args: unknown[]) => {
      if (String(args[0]).includes('Not found')) missing.push(args[0])
    })
    const page = await mountPortfolio(locale)

    expect(missing).toEqual([])
    expect(page.text()).not.toMatch(/\b(portfolio|order|sim)\.[a-zA-Z]/)
  })
})

describe('owner portfolio text', () => {
  it.each<[string, () => Response]>([
    ['with cases and an open page', () => json(200, portfolio({ is_public: true, cases: [SECOND, ownerCase()] }))],
    ['with a closed page', () => json(200, portfolio())],
    ['empty', () => json(200, { slug: null, is_public: false, cases: [] })],
    ['failing', () => apiError(503, 'HTTP_503')],
  ])('has no hardcoded text %s', async (_case, respond) => {
    vi.spyOn(console, 'warn').mockImplementation(() => {})
    useNuxtApp().$i18n.setLocaleMessage('en', markerMessages(readLocale('en')))
    server.get = respond
    const page = await mountPortfolio()

    const data = [
      ...[SECOND, ownerCase()].flatMap((item) => [item.title, item.brief_summary, item.url, item.review_text]),
      '$120',
      `${window.location.origin}/en/p/${SLUG}`,
      ...page.findAll('time').map((time) => time.text()),
    ]
    expect(leftoverText(page.text(), data)).toBe('')
    expect(hardcodedAttributes(page.element, data)).toEqual([])
  })
})
