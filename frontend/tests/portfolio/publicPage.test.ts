// @vitest-environment nuxt
import { mountSuspended, registerEndpoint } from '@nuxt/test-utils/runtime'
import { enableAutoUnmount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import PublicPortfolioPage from '~/pages/p/[slug].vue'
import { hardcodedAttributes, leftoverText, markerMessages, readLocale } from '../support/markers'
import { apiError, json } from '../support/orders'
import { publicCase, publicPortfolio, SLUG } from '../support/portfolio'

const MISSING = 'nobody-0000000000'
const SECOND = publicCase({ title: 'Price list for a car wash', url: 'javascript:alert(1)' })

const server = {
  get: (): Response => json(200, publicPortfolio({ cases: [publicCase(), SECOND] })),
  gets: 0,
  authorization: [] as (string | null)[],
}

registerEndpoint(`/api/v1/public/portfolios/${SLUG}`, {
  method: 'GET',
  handler: (event) => {
    server.gets += 1
    server.authorization.push(event.web?.request?.headers.get('authorization') ?? null)
    return server.get()
  },
})
registerEndpoint(`/api/v1/public/portfolios/${MISSING}`, {
  method: 'GET',
  handler: () => {
    server.gets += 1
    return apiError(404, 'PORTFOLIO_NOT_FOUND')
  },
})

async function mountPublic(slug = SLUG, locale = 'en') {
  const page = await mountSuspended(PublicPortfolioPage, { route: `/${locale}/p/${slug}` })
  await vi.waitFor(() => expect(page.find('.public__status').exists()).toBe(false))
  return page
}

enableAutoUnmount(afterEach)

beforeEach(() => {
  Object.assign(server, {
    get: () => json(200, publicPortfolio({ cases: [publicCase(), SECOND] })),
    gets: 0,
    authorization: [],
  })
})

afterEach(() => {
  vi.restoreAllMocks()
  localStorage.clear()
  clearNuxtData()
  useNuxtApp().$i18n.setLocaleMessage('en', readLocale('en'))
})

describe('public portfolio', () => {
  it('shows the published cases with the simulator notice and no owner controls', async () => {
    const page = await mountPublic()

    expect(page.get('h1').text()).toBe('Practice portfolio')
    expect(page.get('.public__notice').text()).toBe(
      'These projects were completed in a simulator. The clients and competitors are simulated; the work and the deadlines were real.',
    )
    expect(page.get('.public__count').text()).toBe('2 projects')
    expect(page.findAll('.case h3').map((title) => title.text())).toEqual([
      'Landing page for Sunrise Bakery',
      'Price list for a car wash',
    ])
    expect(page.findAll('.case__sim')).toHaveLength(2)
    expect(page.find('[role="switch"]').exists()).toBe(false)
    expect(page.find('.case__order').exists()).toBe(false)
  })

  it('never links an unsafe delivered address', async () => {
    const page = await mountPublic()

    const links = page.findAll('.case__site a').map((link) => link.attributes('href'))
    expect(links).toEqual(['https://sunrise.example.com/'])
    expect(page.html()).not.toContain('href="javascript:')
  })

  it('asks for the page without the visitor credentials, even when signed in', async () => {
    localStorage.setItem('access_token', 'access-1')
    localStorage.setItem('refresh_token', 'refresh-1')

    await mountPublic()

    expect(server.authorization).toEqual([null])
  })

  it('opens for a guest without a sign-in', async () => {
    await navigateTo(`/pt/p/${SLUG}`)

    expect(useRouter().currentRoute.value.path).toBe(`/pt/p/${SLUG}`)
    await navigateTo('/en')
  })

  it('says the portfolio is not there for an unknown or private slug', async () => {
    const page = await mountPublic(MISSING, 'ru')

    expect(page.get('h1').text()).toBe('Портфолио не найдено')
    expect(page.get('.public__problem a').attributes('href')).toBe('/ru')
    expect(page.find('.case').exists()).toBe(false)
    expect(page.find('[role="alert"]').exists()).toBe(false)
    expect(server.gets).toBe(1)
  })

  it('does not ask the backend about a slug it could never have issued', async () => {
    const page = await mountPublic('Not..A_Slug')

    expect(page.get('h1').text()).toBe('Portfolio not found')
    expect(server.gets).toBe(0)
  })

  it('says when nothing is published yet', async () => {
    server.get = () => json(200, publicPortfolio({ cases: [] }))
    const page = await mountPublic()

    expect(page.get('.public__empty h2').text()).toBe('Nothing published yet')
    expect(page.find('.public__notice').exists()).toBe(true)
    expect(page.find('.case').exists()).toBe(false)
  })

  it('offers a retry when the page does not load', async () => {
    vi.spyOn(console, 'warn').mockImplementation(() => {})
    server.get = () => apiError(503, 'HTTP_503')
    const page = await mountPublic()

    expect(page.get('[role="alert"]').text()).toContain("Couldn't load this portfolio")
    server.get = () => json(200, publicPortfolio())
    await page.get('.public__retry').trigger('click')

    await vi.waitFor(() => expect(page.findAll('.case')).toHaveLength(1))
    expect(server.gets).toBe(2)
  })

  it.each([
    ['with published cases', 2, 'index, follow'],
    ['with nothing published', 0, 'noindex'],
  ])('tells crawlers what to do with a page %s', async (_case, count, robots) => {
    server.get = () =>
      json(200, publicPortfolio({ cases: Array.from({ length: count }, () => publicCase()) }))
    await mountPublic()

    await vi.waitFor(() =>
      expect(document.querySelector('meta[name="robots"]')?.getAttribute('content')).toBe(robots),
    )
  })

  it('titles the page in the interface language', async () => {
    await mountPublic(SLUG, 'ru')

    // Mounted without the layout, so without its "– brand" title template (see server.test.ts).
    await vi.waitFor(() => expect(document.title).toBe('Учебное портфолио'))
  })
})

describe('public portfolio in every interface language', () => {
  afterEach(async () => {
    await useNuxtApp().$i18n.setLocale('en')
  })

  it.each(['ru', 'en', 'es', 'pt'])('renders %s without a missing message', async (locale) => {
    const missing: unknown[] = []
    vi.spyOn(console, 'warn').mockImplementation((...args: unknown[]) => {
      if (String(args[0]).includes('Not found')) missing.push(args[0])
    })
    const page = await mountPublic(SLUG, locale)

    expect(missing).toEqual([])
    expect(page.text()).not.toMatch(/\b(publicPortfolio|portfolio|order|sim)\.[a-zA-Z]/)
  })

  it.each([
    [1, '1 проект'],
    [3, '3 проекта'],
    [5, '5 проектов'],
  ])('counts %i projects in Russian', async (count, text) => {
    server.get = () => json(200, publicPortfolio({ cases: Array.from({ length: count }, () => publicCase()) }))
    const page = await mountPublic(SLUG, 'ru')

    expect(page.get('.public__count').text()).toBe(text)
  })
})

describe('public portfolio text', () => {
  it.each([
    ['with cases', SLUG, () => json(200, publicPortfolio({ cases: [publicCase(), SECOND] }))],
    ['empty', SLUG, () => json(200, publicPortfolio({ cases: [] }))],
    ['failing', SLUG, () => apiError(503, 'HTTP_503')],
    ['not found', MISSING, () => json(200, publicPortfolio())],
  ])('has no hardcoded text %s', async (_case, slug, respond) => {
    vi.spyOn(console, 'warn').mockImplementation(() => {})
    useNuxtApp().$i18n.setLocaleMessage('en', markerMessages(readLocale('en')))
    server.get = respond
    const page = await mountPublic(slug)

    const data = [
      ...[publicCase(), SECOND].flatMap((item) => [item.title, item.brief_summary, item.url, item.review_text]),
      '$120',
      ...page.findAll('time').map((time) => time.text()),
    ]
    expect(leftoverText(page.text(), data)).toBe('')
    expect(hardcodedAttributes(page.element, data)).toEqual([])
  })
})
