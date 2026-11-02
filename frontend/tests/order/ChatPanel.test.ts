// @vitest-environment nuxt
import { mountSuspended, registerEndpoint } from '@nuxt/test-utils/runtime'
import { enableAutoUnmount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import ChatPanel from '~/components/order/ChatPanel.vue'
import type { ChatMessage, OrderStatus } from '~/utils/order'
import { hardcodedAttributes, leftoverText, markerMessages, readLocale } from '../support/markers'
import { apiError, json, message, ORDER_ID } from '../support/orders'

const NOW = Date.parse('2026-11-02T10:00:00Z')
const CLIENT = 'Marta Kowalska'
const at = (offsetMs: number): string => new Date(NOW + offsetMs).toISOString()

const server = {
  list: (): Response | Promise<Response> => json(200, [] as ChatMessage[]),
  send: (text: string): Response | Promise<Response> =>
    json(201, message({ role: 'user', content: text, deliver_at: new Date().toISOString() })),
  gets: 0,
  posts: [] as unknown[],
}

registerEndpoint(`/api/v1/orders/${ORDER_ID}/messages`, {
  method: 'GET',
  handler: () => {
    server.gets += 1
    return server.list()
  },
})

registerEndpoint(`/api/v1/orders/${ORDER_ID}/messages`, {
  method: 'POST',
  handler: async (event) => {
    const body = (await event.web?.request?.json()) as { text: string }
    server.posts.push(body)
    return server.send(body.text)
  },
})

function mountChat(status: OrderStatus = 'negotiating') {
  return mountSuspended(ChatPanel, {
    props: { orderId: ORDER_ID, status, clientName: CLIENT },
  })
}

type Chat = Awaited<ReturnType<typeof mountChat>>

/** Lets in-flight requests settle; real macrotasks, since only timers and Date are faked. */
async function until(check: () => boolean): Promise<void> {
  for (let round = 0; round < 100 && !check(); round += 1) {
    await new Promise((resolve) => setImmediate(resolve))
  }
  expect(check()).toBe(true)
}

/** Moves the fake clock to the next poll and waits for its response. */
async function nextPoll(): Promise<void> {
  const before = server.gets
  await vi.advanceTimersByTimeAsync(5_000)
  await until(() => server.gets === before + 1)
  await new Promise((resolve) => setImmediate(resolve))
}

const texts = (chat: Chat): string[] => chat.findAll('.chat__text').map((node) => node.text())

function useClock(): void {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'Date'] })
  vi.setSystemTime(NOW)
}

function gate() {
  let open: () => void = () => {}
  const opened = new Promise<void>((resolve) => {
    open = resolve
  })
  return { open, opened }
}

let visibility: DocumentVisibilityState = 'visible'

enableAutoUnmount(afterEach)

beforeEach(() => {
  server.list = () => json(200, [])
  server.send = (text) =>
    json(201, message({ role: 'user', content: text, deliver_at: new Date().toISOString() }))
  server.gets = 0
  server.posts = []
  visibility = 'visible'
  vi.spyOn(document, 'visibilityState', 'get').mockImplementation(() => visibility)
  localStorage.setItem('access_token', 'access-1')
  localStorage.setItem('refresh_token', 'refresh-1')
})

afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
  localStorage.clear()
  useNuxtApp().$i18n.setLocaleMessage('en', readLocale('en'))
})

describe('ChatPanel polling', () => {
  it('loads the chat at once and polls it every 5 seconds', async () => {
    useClock()
    await mountChat()
    await until(() => server.gets === 1)

    await vi.advanceTimersByTimeAsync(4_999)
    expect(server.gets).toBe(1)
    await vi.advanceTimersByTimeAsync(1)
    await until(() => server.gets === 2)
    await vi.advanceTimersByTimeAsync(5_000)
    await until(() => server.gets === 3)
  })

  it('never sends a poll while the previous one is pending', async () => {
    useClock()
    const slow = gate()
    server.list = async () => {
      await slow.opened
      return json(200, [])
    }
    await mountChat()
    await until(() => server.gets === 1)

    await vi.advanceTimersByTimeAsync(20_000)
    expect(server.gets).toBe(1)

    slow.open()
    await until(() => server.gets === 1)
    await vi.advanceTimersByTimeAsync(5_000)
    await until(() => server.gets === 2)
  })

  it('stops polling when it unmounts', async () => {
    useClock()
    const chat = await mountChat()
    await until(() => server.gets === 1)

    chat.unmount()
    await vi.advanceTimersByTimeAsync(30_000)

    expect(server.gets).toBe(1)
  })

  it('fetches once more and then stops when the order reaches a final status', async () => {
    useClock()
    const chat = await mountChat('in_progress')
    await until(() => server.gets === 1)

    const notice = message({ role: 'system', content: 'Order closed.', deliver_at: at(0) })
    server.list = () => json(200, [notice])
    await chat.setProps({ status: 'expired' })
    await until(() => server.gets === 2)
    await until(() => texts(chat).includes('Order closed.'))

    await vi.advanceTimersByTimeAsync(60_000)
    expect(server.gets).toBe(2)
  })

  it('loads a closed order once and never polls it', async () => {
    useClock()
    await mountChat('reviewed')
    await until(() => server.gets === 1)

    await vi.advanceTimersByTimeAsync(60_000)

    expect(server.gets).toBe(1)
  })

  it('pauses while the tab is hidden and catches up when it is shown again', async () => {
    useClock()
    await mountChat()
    await until(() => server.gets === 1)

    visibility = 'hidden'
    document.dispatchEvent(new Event('visibilitychange'))
    await vi.advanceTimersByTimeAsync(60_000)
    expect(server.gets).toBe(1)

    visibility = 'visible'
    document.dispatchEvent(new Event('visibilitychange'))
    await until(() => server.gets === 2)
  })

  it('backs off after a failed poll, says so, and recovers', async () => {
    useClock()
    server.list = () => apiError(503, 'HTTP_503')
    const chat = await mountChat()
    await until(() => server.gets === 1)
    await until(() => chat.find('.chat__poll-error').exists())
    expect(chat.get('.chat__poll-error').text()).toBe("Couldn't load the chat. Retrying…")

    await vi.advanceTimersByTimeAsync(5_000)
    expect(server.gets).toBe(1)
    const back = message({ content: 'Back online', deliver_at: at(-1000) })
    server.list = () => json(200, [back])
    await vi.advanceTimersByTimeAsync(5_000)
    await until(() => texts(chat).includes('Back online'))
    expect(chat.find('.chat__poll-error').exists()).toBe(false)
  })

  it('stops polling when the order is gone', async () => {
    useClock()
    server.list = () => apiError(404, 'ORDER_NOT_FOUND')
    await mountChat()
    await until(() => server.gets === 1)

    await vi.advanceTimersByTimeAsync(120_000)

    expect(server.gets).toBe(1)
  })
})

describe('ChatPanel messages', () => {
  it('shows only delivered messages and reveals a held-back one when its time comes', async () => {
    useClock()
    const delivered = message({ content: 'Delivered reply', deliver_at: at(-60_000) })
    // 70 s ahead: beyond the tolerance for a slow local clock.
    const early = message({ content: 'Reply still on its way', deliver_at: at(70_000) })
    server.list = () => json(200, [delivered, early])
    const chat = await mountChat()
    await until(() => texts(chat).length > 0)

    expect(texts(chat)).toEqual(['Delivered reply'])

    await nextPoll()
    expect(texts(chat)).toEqual(['Delivered reply'])
    await nextPoll()
    await until(() => texts(chat).length === 2)
    expect(texts(chat)).toEqual(['Delivered reply', 'Reply still on its way'])
  })

  it('renders message content as text, never as HTML', async () => {
    const content = '<img src="x" onerror="alert(1)"><b>bold</b>\nsecond line'
    const risky = message({ content, deliver_at: '2026-11-02T09:00:00Z' })
    server.list = () => json(200, [risky])
    const chat = await mountChat()
    await vi.waitFor(() => expect(texts(chat)).toHaveLength(1))

    const bubble = chat.get('.chat__text')
    expect(bubble.element.textContent).toBe(content)
    expect(bubble.find('img').exists()).toBe(false)
    expect(bubble.find('b').exists()).toBe(false)
  })

  it('keeps one copy of each message across polls', async () => {
    useClock()
    const first = message({ content: 'Hello', deliver_at: at(-5000) })
    server.list = () => json(200, [first, first])
    const chat = await mountChat()
    await until(() => texts(chat).length > 0)
    await vi.advanceTimersByTimeAsync(5_000)
    await until(() => server.gets === 2)

    expect(texts(chat)).toEqual(['Hello'])
  })

  it('marks the client as simulated and the user as themselves', async () => {
    const conversation = [
      message({ role: 'client', content: 'Hi there', deliver_at: '2026-11-02T09:00:00Z' }),
      message({ role: 'user', content: 'Hello', deliver_at: '2026-11-02T09:01:00Z' }),
      message({ role: 'system', content: 'Notice text', deliver_at: '2026-11-02T09:02:00Z' }),
    ]
    server.list = () => json(200, conversation)
    const chat = await mountChat()
    await vi.waitFor(() => expect(texts(chat)).toHaveLength(3))

    expect(chat.get('.chat__head').text()).toContain('simulated')
    expect(chat.get('.chat__head .sim-value').text()).toBe(CLIENT)
    const [client, user, system] = chat.findAll('.chat__message')
    expect(client!.classes()).toContain('chat__message--client')
    expect(client!.get('.chat__author .sim-value').text()).toBe(CLIENT)
    expect(client!.get('.chat__author .sim-value').attributes('title')).toBe(
      'Generated by the platform. No real person is behind it.',
    )
    expect(user!.classes()).toContain('chat__message--user')
    expect(user!.get('.chat__author').text()).toBe('You')
    expect(user!.find('.sim-value').exists()).toBe(false)
    expect(system!.classes()).toContain('chat__message--system')
  })

  it('emits activity when a new client message arrives, not for the first load', async () => {
    useClock()
    const earlier = message({ content: 'Earlier', deliver_at: at(-60_000) })
    server.list = () => json(200, [earlier])
    const chat = await mountChat()
    await until(() => texts(chat).length === 1)
    await vi.advanceTimersByTimeAsync(5_000)
    await until(() => server.gets === 2)
    expect(chat.emitted('activity')).toBeUndefined()

    const deal = message({ content: 'Deal: $120 in 3 days', deliver_at: at(6000) })
    server.list = () => json(200, [earlier, deal])
    await vi.advanceTimersByTimeAsync(5_000)
    await until(() => texts(chat).includes('Deal: $120 in 3 days'))

    expect(texts(chat)).toEqual(['Earlier', 'Deal: $120 in 3 days'])
    expect(chat.emitted('activity')).toHaveLength(1)
  })
})

describe('ChatPanel typing indicator', () => {
  it('shows the client typing while a reply to the last user message is pending', async () => {
    useClock()
    const hello = message({ role: 'client', content: 'Hi', deliver_at: at(-120_000) })
    const question = message({ role: 'user', content: 'What about the map?', deliver_at: at(-30_000) })
    server.list = () => json(200, [hello, question])
    const chat = await mountChat()
    await until(() => texts(chat).length === 2)

    expect(chat.get('.chat__typing').text()).toBe(`${CLIENT} is typing…`)

    const reply = message({ role: 'client', content: 'An embedded map is fine.', deliver_at: at(4_000) })
    server.list = () => json(200, [hello, question, reply])
    await nextPoll()
    await until(() => texts(chat).length === 3)
    expect(chat.find('.chat__typing').exists()).toBe(false)
  })

  it('stops showing it once the reply is long overdue', async () => {
    useClock()
    const unanswered = message({ role: 'user', content: 'Anyone there?', deliver_at: at(-31 * 60_000) })
    server.list = () => json(200, [unanswered])
    const chat = await mountChat()
    await until(() => texts(chat).length === 1)

    expect(chat.find('.chat__typing').exists()).toBe(false)
  })

  it('does not show it in a closed chat', async () => {
    const last = message({ role: 'user', content: 'Done!', deliver_at: new Date().toISOString() })
    server.list = () => json(200, [last])
    const chat = await mountChat('delivered')
    await vi.waitFor(() => expect(texts(chat)).toHaveLength(1))

    expect(chat.find('.chat__typing').exists()).toBe(false)
  })
})

describe('ChatPanel send box', () => {
  it('sends the trimmed message, shows it once and clears the draft', async () => {
    const chat = await mountChat()
    await vi.waitFor(() => expect(server.gets).toBe(1))

    await chat.get('textarea').setValue('  Can the map be a static image?  ')
    await chat.get('form').trigger('submit')

    await vi.waitFor(() => expect(texts(chat)).toEqual(['Can the map be a static image?']))
    expect(server.posts).toEqual([{ text: 'Can the map be a static image?' }])
    expect((chat.get('textarea').element as HTMLTextAreaElement).value).toBe('')
    expect(chat.emitted('activity')).toHaveLength(1)
  })

  it('locks the send box while the message is being sent', async () => {
    const slow = gate()
    server.send = async (text) => {
      await slow.opened
      return json(201, message({ role: 'user', content: text, deliver_at: new Date().toISOString() }))
    }
    const chat = await mountChat()
    await chat.get('textarea').setValue('Hello')

    await chat.get('form').trigger('submit')
    await vi.waitFor(() => expect(server.posts).toHaveLength(1))
    expect(chat.get('textarea').attributes('disabled')).toBeDefined()
    expect(chat.get('.chat__send').attributes('disabled')).toBeDefined()
    expect(chat.get('.chat__send').text()).toBe('Sending…')
    await chat.get('form').trigger('submit')

    slow.open()
    await vi.waitFor(() => expect(texts(chat)).toEqual(['Hello']))
    expect(server.posts).toHaveLength(1)
  })

  it('does not send a blank message and caps the length at the backend limit', async () => {
    const chat = await mountChat()
    await chat.get('textarea').setValue('   ')

    expect(chat.get('.chat__send').attributes('disabled')).toBeDefined()
    await chat.get('form').trigger('submit')
    expect(server.posts).toEqual([])
    expect(chat.get('textarea').attributes('maxlength')).toBe('4000')
  })

  it('shows a character count near the limit', async () => {
    const chat = await mountChat()
    expect(chat.find('.chat__counter').exists()).toBe(false)

    await chat.get('textarea').setValue('x'.repeat(3600))

    expect(chat.get('.chat__counter').text()).toBe('3600 of 4000 characters')
  })

  it.each(['applied', 'negotiating', 'agreed', 'in_progress'] as const)(
    'accepts messages while the order is %s',
    async (status) => {
      const chat = await mountChat(status)

      expect(chat.get('textarea').attributes('disabled')).toBeUndefined()
    },
  )

  it.each([
    ['delivered', 'The chat is closed while your delivery is reviewed.'],
    ['reviewed', 'This order is closed. The chat is read-only.'],
    ['failed', 'This order is closed. The chat is read-only.'],
    ['expired', 'This order is closed. The chat is read-only.'],
  ] as const)('disables the send box when the order is %s', async (status, hint) => {
    const chat = await mountChat(status)
    await chat.get('textarea').setValue('Still there?')

    expect(chat.get('textarea').attributes('disabled')).toBeDefined()
    expect(chat.get('.chat__send').attributes('disabled')).toBeDefined()
    expect(chat.get('.chat__hint').text()).toBe(hint)
    await chat.get('form').trigger('submit')
    expect(server.posts).toEqual([])
  })

  it.each([
    [409, 'CHAT_LIMIT_REACHED', "You've reached the message limit for this order.", false],
    [409, 'CHAT_CLOSED', 'The chat for this order is closed.', true],
    [422, 'CHAT_MESSAGE_INVALID', 'A message needs 1 to 4000 characters.', false],
    [502, 'HTTP_502', "The message didn't send. Try again in a moment.", false],
  ])('explains a %i %s and keeps the draft', async (status, code, text, activity) => {
    server.send = () => apiError(status, code)
    const chat = await mountChat()
    await chat.get('textarea').setValue('My offer: $100')

    await chat.get('form').trigger('submit')

    await vi.waitFor(() => expect(chat.find('.chat__send-error').exists()).toBe(true))
    expect(chat.get('.chat__send-error').text()).toBe(text)
    expect(chat.get('.chat__send-error').attributes('role')).toBe('alert')
    expect((chat.get('textarea').element as HTMLTextAreaElement).value).toBe('My offer: $100')
    expect(texts(chat)).toEqual([])
    expect(chat.emitted('activity') !== undefined).toBe(activity)
  })
})

describe('ChatPanel text', () => {
  it('has no hardcoded text', async () => {
    useNuxtApp().$i18n.setLocaleMessage('en', markerMessages(readLocale('en')))
    const sent = new Date(Date.now() - 1000).toISOString()
    const items = [
      message({ role: 'client', content: 'Hi there', deliver_at: '2026-11-01T09:00:00Z' }),
      message({ role: 'system', content: 'Notice text', deliver_at: '2026-11-01T09:01:00Z' }),
      message({ role: 'user', content: 'Hello', deliver_at: sent }),
    ]
    server.list = () => json(200, items)
    server.send = () => apiError(409, 'CHAT_LIMIT_REACHED')
    const chat = await mountChat('applied')
    await vi.waitFor(() => expect(texts(chat)).toHaveLength(3))
    await chat.get('textarea').setValue('x'.repeat(3900))
    await chat.get('form').trigger('submit')
    await vi.waitFor(() => expect(chat.find('.chat__send-error').exists()).toBe(true))

    const times = chat.findAll('time').map((time) => time.text())
    const data = [CLIENT, 'Hi there', 'Notice text', 'Hello', ...times]
    expect(chat.text()).toContain('⟦order.chat.typing')
    expect(leftoverText(chat.text(), data)).toBe('')
    expect(hardcodedAttributes(chat.element, data)).toEqual([])
  })
})
