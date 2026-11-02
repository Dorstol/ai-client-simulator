// @vitest-environment nuxt
import { mountSuspended, registerEndpoint } from '@nuxt/test-utils/runtime'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import ContractCard from '~/components/order/ContractCard.vue'
import type { Order } from '~/utils/order'
import { hardcodedAttributes, leftoverText, markerMessages, readLocale } from '../support/markers'
import { apiError, json, negotiatingOrder, order, ORDER_ID } from '../support/orders'

const server = {
  confirm: (): Response => json(200, order({ status: 'in_progress', deadline_at: '2026-11-05T12:00:00Z' })),
  calls: 0,
}

registerEndpoint(`/api/v1/orders/${ORDER_ID}/confirm`, {
  method: 'POST',
  handler: () => {
    server.calls += 1
    return server.confirm()
  },
})

const mountCard = (subject: Order) => mountSuspended(ContractCard, { props: { order: subject } })

beforeEach(() => {
  server.confirm = () =>
    json(200, order({ status: 'in_progress', deadline_at: '2026-11-05T12:00:00Z' }))
  server.calls = 0
  localStorage.setItem('access_token', 'access-1')
  localStorage.setItem('refresh_token', 'refresh-1')
})

afterEach(() => {
  localStorage.clear()
  useNuxtApp().$i18n.setLocaleMessage('en', readLocale('en'))
})

describe('ContractCard', () => {
  it('ContractCard disables Confirm without terms', async () => {
    const card = await mountCard(negotiatingOrder())

    const button = card.get('.contract__confirm')
    expect(button.attributes('disabled')).toBeDefined()
    expect(card.findAll('.contract__terms dd').map((value) => value.text())).toEqual([
      'Not agreed yet',
      'Not agreed yet',
      'Not agreed yet',
    ])
    const hint = card.get('.contract__hint')
    expect(hint.text()).toContain('Agree on price, deadline and scope')
    expect(button.attributes('aria-describedby')).toBe(hint.attributes('id'))

    await button.trigger('click')
    expect(server.calls).toBe(0)
  })

  it.each([
    ['price', { agreed_price_cents: null }],
    ['deadline', { agreed_deadline_days: null }],
    ['scope', { agreed_scope: null }],
  ])('keeps Confirm disabled while the %s is missing', async (_part, missing) => {
    const card = await mountCard(order({ ...missing }))

    expect(card.get('.contract__confirm').attributes('disabled')).toBeDefined()
  })

  it('shows the agreed terms and enables Confirm', async () => {
    const card = await mountCard(order())

    expect(card.findAll('.contract__terms dd').map((value) => value.text())).toEqual([
      '$120',
      '3 days',
      'One responsive page: menu, hours, map.',
    ])
    expect(card.get('.contract__confirm').attributes('disabled')).toBeUndefined()
    expect(card.get('.contract__hint').text()).toBe(
      'The 3-day deadline starts the moment you confirm.',
    )
  })

  it('confirms the contract and hands the started order to the page', async () => {
    const card = await mountCard(order())

    await card.get('.contract__confirm').trigger('click')

    await vi.waitFor(() => expect(card.emitted('confirmed')).toHaveLength(1))
    expect(server.calls).toBe(1)
    expect(card.emitted('confirmed')![0]![0]).toMatchObject({
      status: 'in_progress',
      deadline_at: '2026-11-05T12:00:00Z',
    })
  })

  it('cannot be confirmed twice while the request is pending', async () => {
    let release: (() => void) | undefined
    const gate = new Promise<void>((resolve) => {
      release = resolve
    })
    registerEndpoint(`/api/v1/orders/${ORDER_ID}-slow/confirm`, {
      method: 'POST',
      handler: async () => {
        server.calls += 1
        await gate
        return json(200, order({ id: `${ORDER_ID}-slow`, status: 'in_progress' }))
      },
    })
    const card = await mountCard(order({ id: `${ORDER_ID}-slow` }))

    await card.get('.contract__confirm').trigger('click')
    await vi.waitFor(() => expect(server.calls).toBe(1))
    expect(card.get('.contract__confirm').attributes('disabled')).toBeDefined()
    expect(card.get('.contract__confirm').text()).toBe('Confirming…')
    await card.get('.contract__confirm').trigger('click')

    release!()
    await vi.waitFor(() => expect(card.emitted('confirmed')).toHaveLength(1))
    expect(server.calls).toBe(1)
  })

  it('shows the signed contract with its due date instead of the button', async () => {
    const card = await mountCard(
      order({ status: 'in_progress', deadline_at: '2026-11-05T12:00:00Z' }),
    )

    expect(card.find('.contract__confirm').exists()).toBe(false)
    expect(card.get('.contract__signed').text()).toMatch(/^Confirmed\. Due Nov 5, 2026/)
    expect(card.get('.contract__state').text()).toBe('Signed')
  })

  it.each([
    [409, 'ORDER_TERMS_NOT_AGREED', "The client hasn't agreed to terms yet", false],
    [409, 'ORDER_INVALID_TRANSITION', 'The order changed in the meantime', true],
    [404, 'ORDER_NOT_FOUND', 'This order is no longer available', true],
    [500, 'HTTP_500', "Confirmation didn't go through", false],
  ])('explains a %i %s', async (status, code, text, stale) => {
    server.confirm = () => apiError(status, code)
    const card = await mountCard(order())

    await card.get('.contract__confirm').trigger('click')

    await vi.waitFor(() => expect(card.find('.contract__error').exists()).toBe(true))
    const error = card.get('.contract__error')
    expect(error.attributes('role')).toBe('alert')
    expect(error.text()).toContain(text)
    expect(error.text()).not.toContain('backend says')
    expect(card.emitted('stale') !== undefined).toBe(stale)
    expect(card.emitted('confirmed')).toBeUndefined()
    expect(card.get('.contract__confirm').attributes('disabled')).toBeUndefined()
  })

  it('has no hardcoded text', async () => {
    useNuxtApp().$i18n.setLocaleMessage('en', markerMessages(readLocale('en')))
    server.confirm = () => apiError(409, 'ORDER_TERMS_NOT_AGREED')
    const agreed = order()
    const data = [agreed.agreed_scope!, '$120']

    const empty = await mountCard(negotiatingOrder())
    const ready = await mountCard(agreed)
    await ready.get('.contract__confirm').trigger('click')
    await vi.waitFor(() => expect(ready.find('.contract__error').exists()).toBe(true))
    const signed = await mountCard(order({ status: 'in_progress', deadline_at: '2026-11-05T12:00:00Z' }))

    for (const card of [empty, ready, signed]) {
      expect(leftoverText(card.text(), data)).toBe('')
      expect(hardcodedAttributes(card.element, data)).toEqual([])
    }
  })
})
