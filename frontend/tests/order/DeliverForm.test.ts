// @vitest-environment nuxt
import { mountSuspended, registerEndpoint } from '@nuxt/test-utils/runtime'
import { enableAutoUnmount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import DeliverForm from '~/components/order/DeliverForm.vue'
import { hardcodedAttributes, leftoverText, markerMessages, readLocale } from '../support/markers'
import { apiError, json, order, ORDER_ID } from '../support/orders'

const DELIVERED = order({
  status: 'delivered',
  deadline_at: '2026-11-05T12:00:00Z',
  delivered_url: 'https://sunrise.example.com/',
  declared_stack: ['html', 'css'],
  delivered_at: '2026-11-04T09:00:00Z',
})

const server = {
  deliver: (_body: unknown): Response => json(200, DELIVERED),
  bodies: [] as unknown[],
}

registerEndpoint(`/api/v1/orders/${ORDER_ID}/deliver`, {
  method: 'POST',
  handler: async (event) => {
    const body = await event.web?.request?.json()
    server.bodies.push(body)
    return server.deliver(body)
  },
})

// Attached, so focus moves can be checked through document.activeElement.
const mountForm = () =>
  mountSuspended(DeliverForm, { props: { orderId: ORDER_ID }, attachTo: document.body })

type Form = Awaited<ReturnType<typeof mountForm>>

async function fill(form: Form, values: { url?: string; repo?: string; stack?: string }) {
  if (values.url !== undefined) await form.get('input[name="url"]').setValue(values.url)
  if (values.repo !== undefined) await form.get('input[name="repo_url"]').setValue(values.repo)
  if (values.stack !== undefined) await form.get('input[name="declared_stack"]').setValue(values.stack)
}

async function submitted(form: Form) {
  await form.get('form').trigger('submit')
  await vi.waitFor(() => expect(form.get('fieldset').attributes('disabled')).toBeUndefined())
}

enableAutoUnmount(afterEach)

beforeEach(() => {
  server.deliver = () => json(200, DELIVERED)
  server.bodies = []
  localStorage.setItem('access_token', 'access-1')
  localStorage.setItem('refresh_token', 'refresh-1')
})

afterEach(() => {
  localStorage.clear()
  useNuxtApp().$i18n.setLocaleMessage('en', readLocale('en'))
})

describe('DeliverForm', () => {
  it('DeliverForm shows the UNSAFE_URL message returned by the API', async () => {
    server.deliver = () => apiError(422, 'UNSAFE_URL', 'The URL must be a public http(s) address')
    const form = await mountForm()
    await fill(form, { url: 'http://10.0.0.5/admin', stack: 'html, css' })

    await submitted(form)

    const input = form.get('input[name="url"]')
    const error = form.get('.deliver__field-error')
    expect(error.text()).toBe(
      "This address isn't reachable from the internet. Use a public http or https link on port 80 or 443.",
    )
    expect(input.attributes('aria-invalid')).toBe('true')
    expect(input.attributes('aria-describedby')).toContain(error.attributes('id'))
    expect(form.findAll('.deliver__field-error')).toHaveLength(1)
    expect(form.find('.deliver__form-error').exists()).toBe(false)
    expect(form.emitted('delivered')).toBeUndefined()
    expect(document.activeElement).toBe(input.element)
  })

  it('shows the UNSAFE_URL message in the interface language', async () => {
    server.deliver = () => apiError(422, 'UNSAFE_URL')
    await useNuxtApp().$i18n.setLocale('ru')
    try {
      const form = await mountForm()
      await fill(form, { url: 'http://localhost/', stack: 'html' })

      await submitted(form)

      expect(form.get('.deliver__field-error').text()).toBe(readMessage('ru', 'unsafeUrl'))
    } finally {
      await useNuxtApp().$i18n.setLocale('en')
    }
  })

  it('delivers the trimmed fields and hands the delivered order to the page', async () => {
    const form = await mountForm()
    await fill(form, {
      url: '  https://sunrise.example.com/  ',
      repo: ' https://github.com/me/sunrise ',
      stack: ' html, css ',
    })

    await submitted(form)

    expect(server.bodies).toEqual([
      {
        url: 'https://sunrise.example.com/',
        repo_url: 'https://github.com/me/sunrise',
        declared_stack: 'html, css',
      },
    ])
    expect(form.emitted('delivered')).toEqual([[DELIVERED]])
    expect(form.find('[role="alert"]').exists()).toBe(false)
  })

  it('sends no repository when the field is left empty', async () => {
    const form = await mountForm()
    await fill(form, { url: 'https://sunrise.example.com/', stack: 'html' })

    await submitted(form)

    expect(server.bodies).toEqual([
      { url: 'https://sunrise.example.com/', repo_url: null, declared_stack: 'html' },
    ])
  })

  it('asks for the URL and the stack before sending anything', async () => {
    const form = await mountForm()
    await fill(form, { url: '   ', stack: '' })

    await submitted(form)

    expect(server.bodies).toEqual([])
    expect(form.findAll('.deliver__field-error').map((error) => error.text())).toEqual([
      'Enter the address of the finished site.',
      'List the technologies you used.',
    ])
    expect(form.get('input[name="declared_stack"]').attributes('aria-invalid')).toBe('true')
    expect(document.activeElement).toBe(form.get('input[name="url"]').element)
  })

  it('clears a field error as soon as the field changes', async () => {
    const form = await mountForm()
    await submitted(form)
    expect(form.findAll('.deliver__field-error')).toHaveLength(2)

    await fill(form, { url: 'https://sunrise.example.com/' })

    expect(form.findAll('.deliver__field-error')).toHaveLength(1)
    expect(form.get('input[name="url"]').attributes('aria-invalid')).toBeUndefined()
  })

  it.each([
    ['DELIVERY_INVALID_REPO_URL', 'repo_url', 'Use a GitHub repository link'],
    ['DELIVERY_DECLARED_STACK_INVALID', 'declared_stack', 'List 1 to 10 technologies'],
  ])('puts %s next to its field', async (code, name, text) => {
    server.deliver = () => apiError(422, code)
    const form = await mountForm()
    await fill(form, { url: 'https://sunrise.example.com/', repo: 'gitlab.com/x', stack: 'html' })

    await submitted(form)

    const input = form.get(`input[name="${name}"]`)
    const error = form.get('.deliver__field-error')
    expect(error.text()).toContain(text)
    expect(input.attributes('aria-describedby')).toContain(error.attributes('id'))
  })

  it.each([
    ['DELIVERY_NOT_ALLOWED', () => apiError(409, 'DELIVERY_NOT_ALLOWED'), 'Only an order in progress can be delivered', true],
    ['DELIVERY_WINDOW_CLOSED', () => apiError(409, 'DELIVERY_WINDOW_CLOSED'), 'grace period have passed', true],
    ['NETWORK_ERROR', () => apiError(503, 'NETWORK_ERROR'), "Couldn't reach the server", false],
    ['a bare 500', () => new Response('Internal Server Error', { status: 500 }), "The delivery didn't go through", false],
  ])('explains %s for the whole form', async (_case, response, text, stale) => {
    server.deliver = response
    const form = await mountForm()
    await fill(form, { url: 'https://sunrise.example.com/', stack: 'html' })

    await submitted(form)

    const error = form.get('.deliver__form-error')
    expect(error.attributes('role')).toBe('alert')
    expect(error.text()).toContain(text)
    expect(error.text()).not.toContain('backend says')
    expect(form.emitted('stale') !== undefined).toBe(stale)
  })

  it('falls back to the API message, as plain text, for a code it does not know', async () => {
    server.deliver = () => apiError(422, 'DELIVERY_SOMETHING_NEW', 'Use <b>https</b> only')
    const form = await mountForm()
    await fill(form, { url: 'https://sunrise.example.com/', stack: 'html' })

    await submitted(form)

    const error = form.get('.deliver__form-error')
    expect(error.text()).toBe('Use <b>https</b> only')
    expect(error.find('b').exists()).toBe(false)
  })

  it('locks the form while the delivery is pending', async () => {
    let release: (() => void) | undefined
    const gate = new Promise<void>((resolve) => {
      release = resolve
    })
    registerEndpoint(`/api/v1/orders/${ORDER_ID}-slow/deliver`, {
      method: 'POST',
      handler: async () => {
        server.bodies.push('slow')
        await gate
        return json(200, DELIVERED)
      },
    })
    const form = await mountSuspended(DeliverForm, { props: { orderId: `${ORDER_ID}-slow` } })
    await fill(form, { url: 'https://sunrise.example.com/', stack: 'html' })

    await form.get('form').trigger('submit')
    await vi.waitFor(() => expect(server.bodies).toEqual(['slow']))

    expect(form.get('fieldset').attributes('disabled')).toBeDefined()
    expect(form.get('.deliver__submit').text()).toBe('Delivering…')
    await form.get('form').trigger('submit')
    release!()
    await vi.waitFor(() => expect(form.emitted('delivered')).toHaveLength(1))
    expect(server.bodies).toEqual(['slow'])
  })

  it('has no hardcoded text', async () => {
    useNuxtApp().$i18n.setLocaleMessage('en', markerMessages(readLocale('en')))
    server.deliver = () => apiError(422, 'UNSAFE_URL')
    const form = await mountForm()
    await fill(form, { url: 'http://10.0.0.5/', stack: 'html' })
    await submitted(form)

    expect(form.text()).toContain('⟦order.deliver.errors.unsafeUrl⟧')
    expect(leftoverText(form.text(), [])).toBe('')
    expect(hardcodedAttributes(form.element, [])).toEqual([])
  })
})

function readMessage(locale: string, key: string): string {
  const messages = readLocale(locale) as { order: { deliver: { errors: Record<string, string> } } }
  return messages.order.deliver.errors[key]!
}
