// @vitest-environment nuxt
import { mountSuspended, registerEndpoint } from '@nuxt/test-utils/runtime'
import { enableAutoUnmount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import OrderPage from '~/pages/orders/[id].vue'
import type { ChatMessage, Order } from '~/utils/order'
import { hardcodedAttributes, leftoverText, markerMessages, readLocale } from '../support/markers'
import { apiError, json, message, negotiatingOrder, order, ORDER_ID, review } from '../support/orders'

const IN_PROGRESS = order({ status: 'in_progress', deadline_at: '2026-11-05T12:00:00Z' })
const DELIVERED = order({
  status: 'delivered',
  deadline_at: '2026-11-05T12:00:00Z',
  delivered_url: 'https://sunrise.example.com/',
  repo_url: 'https://github.com/me/sunrise',
  declared_stack: ['html', 'css'],
  delivered_at: '2026-11-04T09:00:00Z',
})

const server = {
  order: (): Response | Promise<Response> => json(200, order()),
  messages: [] as ChatMessage[],
  confirm: (): Response => json(200, IN_PROGRESS),
  deliver: (): Response => json(200, DELIVERED),
  review: (): Response => json(200, review()),
  orderGets: 0,
}

const base = `/api/v1/orders/${ORDER_ID}`
registerEndpoint(base, {
  method: 'GET',
  handler: () => {
    server.orderGets += 1
    return server.order()
  },
})
registerEndpoint(`${base}/messages`, { method: 'GET', handler: () => json(200, server.messages) })
registerEndpoint(`${base}/messages`, {
  method: 'POST',
  handler: async (event) => {
    const { text } = (await event.web?.request?.json()) as { text: string }
    const sent = message({ role: 'user', content: text, deliver_at: new Date().toISOString() })
    server.messages = [...server.messages, sent]
    return json(201, sent)
  },
})
registerEndpoint(`${base}/confirm`, { method: 'POST', handler: () => server.confirm() })
registerEndpoint(`${base}/deliver`, { method: 'POST', handler: () => server.deliver() })
registerEndpoint(`${base}/review`, { method: 'GET', handler: () => server.review() })
registerEndpoint('/api/v1/orders/not-a-uuid', {
  method: 'GET',
  handler: () => json(422, { detail: [{ loc: ['path', 'order_id'], msg: 'Input should be a valid UUID' }] }),
})

async function mountRoom(id = ORDER_ID) {
  const page = await mountSuspended(OrderPage, { route: `/en/orders/${id}` })
  await vi.waitFor(() => expect(page.find('.room__status').exists()).toBe(false))
  return page
}

type Room = Awaited<ReturnType<typeof mountRoom>>

const currentStep = (page: Room): string => page.get('.track [aria-current="step"]').text()

async function until(check: () => boolean): Promise<void> {
  for (let round = 0; round < 100 && !check(); round += 1) {
    await new Promise((resolve) => setImmediate(resolve))
  }
  expect(check()).toBe(true)
}

enableAutoUnmount(afterEach)

beforeEach(() => {
  Object.assign(server, {
    order: () => json(200, order()),
    messages: [],
    confirm: () => json(200, IN_PROGRESS),
    deliver: () => json(200, DELIVERED),
    review: () => json(200, review()),
    orderGets: 0,
  })
  localStorage.setItem('access_token', 'access-1')
  localStorage.setItem('refresh_token', 'refresh-1')
})

afterEach(() => {
  vi.useRealTimers()
  localStorage.clear()
  useNuxtApp().$i18n.setLocaleMessage('en', readLocale('en'))
})

describe('order room', () => {
  it('shows the order, its simulated client, its progress and the contract', async () => {
    const page = await mountRoom()

    const subject = order()
    expect(page.get('h1').text()).toBe(subject.title)
    expect(page.get('.room__brief-text').text()).toBe(subject.brief)
    expect(page.get('.room__client .sim-value').text()).toBe(subject.client_name)
    expect(page.get('.room__client').text()).toContain('simulated')
    expect(currentStep(page)).toBe('Terms agreed')
    expect(page.find('.contract').exists()).toBe(true)
    expect(page.find('.chat').exists()).toBe(true)
    expect(page.get('.room__back').attributes('href')).toBe('/en/feed')
  })

  it.each([
    ['applied', false],
    ['negotiating', false],
    ['agreed', false],
    ['in_progress', true],
    ['delivered', false],
    ['reviewed', false],
    ['failed', false],
    ['expired', false],
  ] as const)('with a %s order shows the countdown and the delivery form: %s', async (status, shown) => {
    server.order = () =>
      json(200, order({ status, deadline_at: status === 'agreed' ? null : '2026-11-05T12:00:00Z' }))
    const page = await mountRoom()

    expect(page.find('.countdown').exists()).toBe(shown)
    expect(page.find('.deliver').exists()).toBe(shown)
  })

  it('starts the clock once the contract is confirmed', async () => {
    const page = await mountRoom()

    await page.get('.contract__confirm').trigger('click')

    await vi.waitFor(() => expect(page.find('.countdown').exists()).toBe(true))
    expect(currentStep(page)).toBe('In progress')
    expect(page.find('.deliver').exists()).toBe(true)
    expect(page.find('.contract__confirm').exists()).toBe(false)
    expect(page.get('.contract__signed').text()).toContain('Due')
  })

  it('keeps the confirmed order when an older poll answers after it', async () => {
    let release: () => void = () => {}
    let answered = false
    const page = await mountRoom()
    const gate = new Promise<void>((resolve) => {
      release = resolve
    })
    server.order = async () => {
      await gate
      answered = true
      return json(200, order())
    }
    // The chat reports activity after a send, which polls the order again: hold that answer.
    await page.get('.chat textarea').setValue('Confirming now')
    await page.get('.chat form').trigger('submit')
    await vi.waitFor(() => expect(server.orderGets).toBe(2))

    await page.get('.contract__confirm').trigger('click')
    await vi.waitFor(() => expect(page.find('.countdown').exists()).toBe(true))
    release()
    await until(() => answered)
    for (let round = 0; round < 20; round += 1) {
      await new Promise((resolve) => setImmediate(resolve))
    }

    expect(currentStep(page)).toBe('In progress')
    expect(page.find('.countdown').exists()).toBe(true)
  })

  it('moves the order under review once the work is delivered', async () => {
    server.order = () => json(200, IN_PROGRESS)
    const page = await mountRoom()
    await page.get('input[name="url"]').setValue('https://sunrise.example.com/')
    await page.get('input[name="declared_stack"]').setValue('html, css')

    await page.get('.deliver form').trigger('submit')

    await vi.waitFor(() => expect(page.find('.result').exists()).toBe(true))
    expect(page.get('.result__title').text()).toBe('Under review')
    expect(page.find('.deliver').exists()).toBe(false)
    expect(page.find('.countdown').exists()).toBe(false)
    expect(currentStep(page)).toBe('Delivered')
    const site = page.get('.delivery a')
    expect(site.attributes('href')).toBe('https://sunrise.example.com/')
    expect(site.attributes('target')).toBe('_blank')
    expect(site.attributes('rel')).toContain('noopener')
    expect(page.get('.delivery').text()).toContain('html')
    expect(page.get('.chat__hint').text()).toBe('The chat is closed while your delivery is reviewed.')
  })

  it('shows the result of a reviewed order', async () => {
    server.order = () => json(200, { ...DELIVERED, status: 'reviewed' })
    const page = await mountRoom()

    await vi.waitFor(() => expect(page.find('.result__total').exists()).toBe(true))
    expect(page.get('.result__total').text()).toBe('78 of 100')
    expect(currentStep(page)).toBe('Reviewed')
  })

  it('marks a failed order on its progress line and explains why', async () => {
    server.order = () => json(200, negotiatingOrder({ status: 'failed', fail_reason: 'lost_to_competitor' }))
    server.review = () => apiError(404, 'REVIEW_NOT_FOUND')
    const page = await mountRoom()

    expect(currentStep(page)).toBe('Failed')
    expect(page.findAll('.track__step').map((step) => step.text())).toEqual(['Applied', 'Failed'])
    await vi.waitFor(() =>
      expect(page.get('.result__reason').text()).toContain('chose another freelancer'),
    )
  })

  it.each([
    ['a missing or foreign order', ORDER_ID, () => apiError(404, 'ORDER_NOT_FOUND')],
    ['a malformed id', 'not-a-uuid', null],
  ])('says the order is not found for %s', async (_case, id, response) => {
    if (response) server.order = response
    const page = await mountRoom(id)

    expect(page.get('h1').text()).toBe('Order not found')
    expect(page.get('.room__problem a').attributes('href')).toBe('/en/feed')
    expect(page.find('.chat').exists()).toBe(false)
  })

  it('offers a retry when the order does not load', async () => {
    server.order = () => apiError(503, 'HTTP_503')
    const page = await mountRoom()
    expect(page.get('[role="alert"]').text()).toContain("The order didn't load")

    server.order = () => json(200, order())
    await page.get('.room__retry').trigger('click')

    await vi.waitFor(() => expect(page.find('.contract').exists()).toBe(true))
  })

  it('reloads the order when the chat reports activity', async () => {
    server.order = () => json(200, order({ status: 'applied', agreed_price_cents: null }))
    const page = await mountRoom()
    expect(currentStep(page)).toBe('Applied')

    server.order = () => json(200, negotiatingOrder())
    await page.get('.chat textarea').setValue('Hello! A few questions about the menu.')
    await page.get('.chat form').trigger('submit')

    await vi.waitFor(() => expect(currentStep(page)).toBe('Negotiating'))
  })

  it('polls the order every 10 seconds and stops once it is final', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'Date'] })
    server.order = () => json(200, DELIVERED)
    const page = await mountSuspended(OrderPage, { route: `/en/orders/${ORDER_ID}` })
    await until(() => server.orderGets === 1 && page.find('.result').exists())

    await vi.advanceTimersByTimeAsync(9_999)
    expect(server.orderGets).toBe(1)
    server.order = () => json(200, { ...DELIVERED, status: 'reviewed' })
    await vi.advanceTimersByTimeAsync(1)
    await until(() => server.orderGets === 2 && page.find('.result__total').exists())

    await vi.advanceTimersByTimeAsync(60_000)
    expect(server.orderGets).toBe(2)
  })

  it('needs a signed-in user', async () => {
    localStorage.clear()
    // Earlier mounts left the router on this very path, which would make the next a no-op.
    await navigateTo('/en')

    await navigateTo(`/ru/orders/${ORDER_ID}`)

    expect(useRouter().currentRoute.value.path).toBe('/ru/login')
    await navigateTo('/en')
  })
})

describe('order room in every interface language', () => {
  // Switching back later would reload the English messages over a test's marker messages.
  afterEach(async () => {
    await useNuxtApp().$i18n.setLocale('en')
  })

  it.each(['ru', 'en', 'es', 'pt'])('renders %s without a missing message', async (locale) => {
    server.order = () => json(200, IN_PROGRESS)
    const missing: unknown[] = []
    vi.spyOn(console, 'warn').mockImplementation((...args: unknown[]) => {
      if (String(args[0]).includes('Not found')) missing.push(args[0])
    })
    const page = await mountSuspended(OrderPage, { route: `/${locale}/orders/${ORDER_ID}` })
    await vi.waitFor(() => expect(page.find('.deliver').exists()).toBe(true))

    expect(missing).toEqual([])
    expect(page.text()).not.toMatch(/\b(order|sim)\.[a-zA-Z]/)
    vi.restoreAllMocks()
  })

  it.each([
    [1, '1 день', 'Срок в 1 день начнётся с момента подтверждения.'],
    [3, '3 дня', 'Срок в 3 дня начнётся с момента подтверждения.'],
    [5, '5 дней', 'Срок в 5 дней начнётся с момента подтверждения.'],
  ])('uses Russian plural forms for a %i-day contract', async (days, deadline, note) => {
    server.order = () => json(200, order({ agreed_deadline_days: days }))
    const page = await mountSuspended(OrderPage, { route: `/ru/orders/${ORDER_ID}` })
    await vi.waitFor(() => expect(page.find('.contract').exists()).toBe(true))

    expect(page.findAll('.contract__terms dd')[1]!.text()).toBe(deadline)
    expect(page.get('.contract__hint').text()).toBe(note)
  })
})

describe('order room text', () => {
  it.each<[string, Order]>([
    ['agreed', order()],
    ['in progress', IN_PROGRESS],
    ['reviewed', { ...DELIVERED, status: 'reviewed' }],
  ])('has no hardcoded text when %s', async (_case, subject) => {
    useNuxtApp().$i18n.setLocaleMessage('en', markerMessages(readLocale('en')))
    server.order = () => json(200, subject)
    server.messages = [message({ role: 'client', content: 'Hi there', deliver_at: '2026-11-02T09:00:00Z' })]
    const page = await mountRoom()
    await vi.waitFor(() => expect(page.findAll('.chat__text')).toHaveLength(1))
    if (subject.status === 'reviewed') {
      await vi.waitFor(() => expect(page.find('.result__total').exists()).toBe(true))
    }

    const shown = review()
    const times = page.findAll('time').map((time) => time.text())
    const data = [
      subject.title,
      subject.brief,
      subject.client_name,
      subject.agreed_scope!,
      '$120',
      'Hi there',
      subject.delivered_url ?? '',
      subject.repo_url ?? '',
      ...(subject.declared_stack ?? []),
      ...shown.strengths,
      ...shown.gaps,
      shown.review_text,
      ...times,
    ].filter((value) => value !== '')
    expect(leftoverText(page.text(), data)).toBe('')
    expect(hardcodedAttributes(page.element, data)).toEqual([])
  })
})
