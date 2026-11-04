// @vitest-environment nuxt
import { mockNuxtImport, mountSuspended, registerEndpoint } from '@nuxt/test-utils/runtime'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import CallbackPage from '~/pages/auth/google/callback.vue'
import { OAUTH_STATE_KEY } from '~/utils/oauthState'

mockNuxtImport('navigateTo', (original) => vi.fn(original))

const STATE = 'u1Zq-state_from_this_tab'
const USER = { id: 'u1', email: 'dev@example.com', name: 'Dev', picture: null, locale: 'en' }

const json = (status: number, body: unknown): Response =>
  new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })

const server = { exchanged: [] as string[], queryDuringExchange: null as unknown }

registerEndpoint('/api/v1/auth/google/callback', {
  method: 'POST',
  handler: async (event) => {
    const body = (await event.web?.request?.json()) as { code?: string } | undefined
    server.exchanged.push(body?.code ?? '')
    server.queryDuringExchange = { ...useRouter().currentRoute.value.query }
    return json(200, { access_token: 'access-1', refresh_token: 'refresh-1', token_type: 'bearer' })
  },
})

registerEndpoint('/api/v1/auth/me', { method: 'GET', handler: () => json(200, USER) })

async function mountCallback(query: string) {
  const page = await mountSuspended(CallbackPage, { route: `/en/auth/google/callback?${query}` })
  await vi.waitFor(() => expect(page.find('[aria-busy="true"]').exists()).toBe(false), {
    timeout: 2000,
  }).catch(() => undefined)
  return page
}

beforeEach(() => {
  Object.assign(server, { exchanged: [], queryDuringExchange: null })
  sessionStorage.clear()
  localStorage.clear()
  useState('auth:user').value = null
  vi.mocked(navigateTo).mockClear()
  vi.spyOn(console, 'warn').mockImplementation(() => {})
})

afterEach(() => {
  sessionStorage.clear()
  localStorage.clear()
  vi.restoreAllMocks()
})

describe('Google callback page', () => {
  it('exchanges the code when the state matches the one this tab started with', async () => {
    sessionStorage.setItem(OAUTH_STATE_KEY, STATE)
    vi.mocked(navigateTo).mockImplementationOnce(() => Promise.resolve())

    await mountCallback(`code=google-code&state=${STATE}`)

    await vi.waitFor(() => expect(server.exchanged).toEqual(['google-code']))
    await vi.waitFor(() => expect(navigateTo).toHaveBeenCalledWith('/en', { replace: true }))
    expect(localStorage.getItem('access_token')).toBe('access-1')
    expect(sessionStorage.getItem(OAUTH_STATE_KEY)).toBeNull()
  })

  it('drops the code from the address and history before exchanging it', async () => {
    sessionStorage.setItem(OAUTH_STATE_KEY, STATE)
    vi.mocked(navigateTo).mockImplementationOnce(() => Promise.resolve())

    await mountCallback(`code=google-code&state=${STATE}`)

    await vi.waitFor(() => expect(server.exchanged).toEqual(['google-code']))
    expect(server.queryDuringExchange).toEqual({})
  })

  it.each([
    ['a different state', `code=google-code&state=attacker-state`, STATE],
    ['no state in the link', 'code=google-code', STATE],
    ['no state started in this tab', `code=google-code&state=${STATE}`, null],
  ])('refuses %s without exchanging the code', async (_name, query, stored) => {
    if (stored) sessionStorage.setItem(OAUTH_STATE_KEY, stored)

    const page = await mountCallback(query)

    await vi.waitFor(() => expect(page.find('[role="alert"]').exists()).toBe(true))
    expect(page.get('[role="alert"]').text()).toBe(
      "This sign-in didn't start in this browser tab, so it was stopped for your safety. Start again from the sign-in page.",
    )
    expect(server.exchanged).toEqual([])
    expect(localStorage.getItem('access_token')).toBeNull()
  })

  it.each([
    ['access_denied', "Google sign-in was cancelled. Start again when you're ready."],
    [
      'missing_code',
      'The sign-in link has no authorization code. Start again from the sign-in page.',
    ],
    [
      'server_error',
      "Google didn't confirm this sign-in; the link may have been used already. Start again from the sign-in page.",
    ],
  ])('explains an error %s forwarded by the backend', async (code, message) => {
    sessionStorage.setItem(OAUTH_STATE_KEY, STATE)

    const page = await mountCallback(`error=${code}&state=${STATE}`)

    await vi.waitFor(() => expect(page.find('[role="alert"]').exists()).toBe(true))
    expect(page.get('[role="alert"]').text()).toBe(message)
    expect(server.exchanged).toEqual([])
  })
})
