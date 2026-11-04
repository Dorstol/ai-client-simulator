// @vitest-environment nuxt
import { mountSuspended, registerEndpoint } from '@nuxt/test-utils/runtime'
import { enableAutoUnmount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import ResultPanel from '~/components/order/ResultPanel.vue'
import type { Order } from '~/utils/order'
import { hardcodedAttributes, leftoverText, markerMessages, readLocale } from '../support/markers'
import { apiError, json, order, ORDER_ID, review } from '../support/orders'

const server = {
  review: (): Response => json(200, review()),
  gets: 0,
}

registerEndpoint(`/api/v1/orders/${ORDER_ID}/review`, {
  method: 'GET',
  handler: () => {
    server.gets += 1
    return server.review()
  },
})

const DELIVERED = {
  deadline_at: '2026-11-05T12:00:00Z',
  delivered_url: 'https://sunrise.example.com/',
  declared_stack: ['html', 'css'],
  delivered_at: '2026-11-05T10:00:00Z',
} satisfies Partial<Order>

const mountResult = (subject: Order) => mountSuspended(ResultPanel, { props: { order: subject } })

enableAutoUnmount(afterEach)

beforeEach(() => {
  server.review = () => json(200, review())
  server.gets = 0
  localStorage.setItem('access_token', 'access-1')
  localStorage.setItem('refresh_token', 'refresh-1')
})

afterEach(() => {
  localStorage.clear()
  useNuxtApp().$i18n.setLocaleMessage('en', readLocale('en'))
})

describe('ResultPanel', () => {
  it('shows the score, its three parts, strengths, gaps and the client review', async () => {
    const panel = await mountResult(order({ status: 'reviewed', ...DELIVERED }))
    await vi.waitFor(() => expect(panel.find('.result__total').exists()).toBe(true))

    expect(panel.get('.result__title').text()).toBe('Order reviewed')
    expect(panel.get('.result__total').text()).toBe('78 of 100')
    expect(
      panel.findAll('.result__part').map((part) => `${part.get('dt').text()}: ${part.get('dd').text()}`),
    ).toEqual([
      'Acceptance checklist: 40 of 50',
      'Communication: 24 of 30',
      'Deadline: 14 of 20',
    ])
    expect(panel.get('.result__strengths').text()).toContain('Asked about the opening hours early')
    expect(panel.get('.result__gaps').text()).toContain('The map is not keyboard accessible')
    const quote = panel.get('.result__review')
    expect(quote.text()).toContain('Marta here. The page looks lovely on my phone.')
    expect(quote.text()).toContain('simulated')
    expect(quote.get('.sim-value').text()).toBe('Marta Kowalska, client')
    expect(server.gets).toBe(1)
  })

  it('points a reviewed order to the portfolio', async () => {
    const panel = await mountResult(order({ status: 'reviewed', ...DELIVERED }))
    await vi.waitFor(() => expect(panel.find('.result__total').exists()).toBe(true))

    const link = panel.get('.result__portfolio')
    expect(link.attributes('href')).toBe('/en/portfolio')
    expect(link.text()).toBe('See it in your portfolio')
  })

  it.each([
    ['failed', { fail_reason: 'stack_mismatch' }],
    ['delivered', {}],
    ['expired', {}],
  ] as const)('does not point a %s order to the portfolio', async (status, extra) => {
    server.review = () => json(200, review({ total: 0, fail_reason: 'stack_mismatch' }))
    const panel = await mountResult(order({ status, ...DELIVERED, ...extra }))
    await vi.waitFor(() => expect(panel.find('.result__status').exists()).toBe(false))

    expect(panel.find('.result__portfolio').exists()).toBe(false)
  })

  it('explains a stack mismatch next to the review', async () => {
    server.review = () =>
      json(200, review({ total: 0, fail_reason: 'stack_mismatch', strengths: [], gaps: ['Built with React'] }))
    const panel = await mountResult(
      order({ status: 'failed', fail_reason: 'stack_mismatch', ...DELIVERED }),
    )
    await vi.waitFor(() => expect(panel.find('.result__total').exists()).toBe(true))

    expect(panel.get('.result__title').text()).toBe('Order failed')
    expect(panel.get('.result__reason').text()).toBe(
      "The delivered stack doesn't match what the client asked for, so the order failed.",
    )
    expect(panel.get('.result__total').text()).toBe('0 of 100')
    expect(panel.find('.result__strengths').exists()).toBe(false)
  })

  it('explains a lost order, for which no review exists', async () => {
    server.review = () => apiError(404, 'REVIEW_NOT_FOUND')
    const panel = await mountResult(
      order({ status: 'failed', fail_reason: 'lost_to_competitor', agreed_price_cents: null }),
    )
    await vi.waitFor(() => expect(server.gets).toBe(1))
    await vi.waitFor(() => expect(panel.find('.result__status').exists()).toBe(false))

    expect(panel.get('.result__reason').text()).toBe(
      'The client chose another freelancer: the conversation went quiet for too long.',
    )
    expect(panel.find('.result__total').exists()).toBe(false)
    expect(panel.find('[role="alert"]').exists()).toBe(false)
  })

  it('says the work is under review while the order is delivered, without asking for a review', async () => {
    const panel = await mountResult(order({ status: 'delivered', ...DELIVERED }))

    expect(panel.get('.result__title').text()).toBe('Under review')
    expect(panel.get('.result__reason').text()).toContain('Automated checks run against your site')
    expect(server.gets).toBe(0)
  })

  it('loads the review once the order turns from delivered to reviewed', async () => {
    const panel = await mountResult(order({ status: 'delivered', ...DELIVERED }))

    await panel.setProps({ order: order({ status: 'reviewed', ...DELIVERED }) })

    await vi.waitFor(() => expect(panel.find('.result__total').exists()).toBe(true))
    expect(server.gets).toBe(1)
  })

  it('treats a review that is not there yet as still under review', async () => {
    server.review = () => apiError(404, 'REVIEW_NOT_FOUND')
    const panel = await mountResult(order({ status: 'reviewed', ...DELIVERED }))
    await vi.waitFor(() => expect(server.gets).toBe(1))

    await vi.waitFor(() =>
      expect(panel.get('.result__reason').text()).toContain('Automated checks run'),
    )
  })

  it.each([null, 'expired'] as const)('explains an expired order (fail_reason %s)', async (why) => {
    const panel = await mountResult(
      order({ status: 'expired', fail_reason: why, deadline_at: '2026-11-05T12:00:00Z' }),
    )

    expect(panel.get('.result__title').text()).toBe('Order expired')
    expect(panel.get('.result__reason').text()).toBe(
      'The deadline and its grace period passed without a delivery.',
    )
    expect(server.gets).toBe(0)
  })

  it('renders the review text as text, never as HTML', async () => {
    server.review = () => json(200, review({ review_text: '<script>alert(1)</script><i>ok</i>' }))
    const panel = await mountResult(order({ status: 'reviewed', ...DELIVERED }))
    await vi.waitFor(() => expect(panel.find('.result__review').exists()).toBe(true))

    expect(panel.get('.result__quote').element.textContent).toBe('<script>alert(1)</script><i>ok</i>')
    expect(panel.find('.result__quote i').exists()).toBe(false)
  })

  it('offers a retry when the review does not load', async () => {
    server.review = () => apiError(503, 'HTTP_503')
    const panel = await mountResult(order({ status: 'reviewed', ...DELIVERED }))
    await vi.waitFor(() => expect(panel.find('[role="alert"]').exists()).toBe(true))
    expect(panel.get('[role="alert"]').text()).toContain("Couldn't load the review")

    server.review = () => json(200, review())
    await panel.get('.result__retry').trigger('click')

    await vi.waitFor(() => expect(panel.find('.result__total').exists()).toBe(true))
    expect(server.gets).toBe(2)
  })

  it('has no hardcoded text', async () => {
    useNuxtApp().$i18n.setLocaleMessage('en', markerMessages(readLocale('en')))
    const shown = review()
    const data = [...shown.strengths, ...shown.gaps, shown.review_text, 'Marta Kowalska']

    const reviewed = await mountResult(order({ status: 'reviewed', ...DELIVERED }))
    await vi.waitFor(() => expect(reviewed.find('.result__total').exists()).toBe(true))
    const delivered = await mountResult(order({ status: 'delivered', ...DELIVERED }))
    const expired = await mountResult(order({ status: 'expired' }))

    for (const panel of [reviewed, delivered, expired]) {
      expect(leftoverText(panel.text(), data)).toBe('')
      expect(hardcodedAttributes(panel.element, data)).toEqual([])
    }
  })
})
