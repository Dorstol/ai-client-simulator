// @vitest-environment nuxt
import { mockNuxtImport, mountSuspended, registerEndpoint } from '@nuxt/test-utils/runtime'
import { flushPromises, type DOMWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import LoginPage from '~/pages/login.vue'

// Record navigations without performing them, so one test's redirect cannot leak into the next.
mockNuxtImport('navigateTo', () => vi.fn(() => Promise.resolve()))

const USER = { id: 'demo', email: 'demo@example.com', name: 'Demo', picture: null, locale: 'en' }

const json = (status: number, body: unknown): Response =>
  new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })

let demoStatus = 200

registerEndpoint('/api/v1/auth/demo', {
  method: 'POST',
  handler: () =>
    demoStatus === 200
      ? json(200, { access_token: 'access-1', refresh_token: 'refresh-1', token_type: 'bearer' })
      : json(demoStatus, { detail: 'Not Found' }),
})

registerEndpoint('/api/v1/auth/me', { method: 'GET', handler: () => json(200, USER) })

function setDemoLogin(enabled: boolean): void {
  useRuntimeConfig().public.demoLogin = enabled
}

const demoButton = (page: Awaited<ReturnType<typeof mountSuspended>>) =>
  page
    .findAll('button')
    .find((button: DOMWrapper<HTMLButtonElement>) => button.text() === 'Try the demo')

const mounted: Awaited<ReturnType<typeof mountSuspended>>[] = []

// Only navigations the click causes are under test, so the mount's own are cleared.
async function mountLogin() {
  const page = await mountSuspended(LoginPage, { route: '/en/login' })
  mounted.push(page)
  vi.mocked(navigateTo).mockClear()
  return page
}

beforeEach(() => {
  demoStatus = 200
  localStorage.clear()
  useState('auth:user').value = null
  vi.mocked(navigateTo).mockClear()
})

afterEach(() => {
  mounted.splice(0).forEach((page) => page.unmount())
  setDemoLogin(false)
  localStorage.clear()
})

describe('login page demo sign-in', () => {
  it('hides the demo button when demoLogin is off', async () => {
    setDemoLogin(false)

    const page = await mountLogin()

    expect(demoButton(page)).toBeUndefined()
  })

  it('shows the demo button when demoLogin is on', async () => {
    setDemoLogin(true)

    const page = await mountLogin()

    expect(demoButton(page)).toBeDefined()
    expect(page.text()).toContain('No sign-up: a demo account with a ready profile.')
  })

  it('signs in and opens the feed on click', async () => {
    setDemoLogin(true)
    const page = await mountLogin()

    await demoButton(page)?.trigger('click')
    await flushPromises()
    await vi.waitFor(() => expect(navigateTo).toHaveBeenCalled())

    expect(localStorage.getItem('access_token')).toBe('access-1')
    expect(vi.mocked(navigateTo).mock.calls.map((call) => call[0])).toEqual(['/en/feed'])
  })

  it('shows the error when demo sign-in fails', async () => {
    setDemoLogin(true)
    demoStatus = 404
    const page = await mountLogin()

    await demoButton(page)?.trigger('click')
    await vi.waitFor(() =>
      expect(page.text()).toContain('Demo sign-in is not available on this server.'),
    )

    expect(localStorage.getItem('access_token')).toBeNull()
    expect(navigateTo).not.toHaveBeenCalled()
  })
})
