// @vitest-environment nuxt
import { mockNuxtImport, registerEndpoint } from '@nuxt/test-utils/runtime'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useAuthStore } from '~/stores/auth'
import { OAUTH_STATE_KEY } from '~/utils/oauthState'

mockNuxtImport('navigateTo', (original) => vi.fn(original))

const USER = {
  id: '6f1c2b8e-1d8a-4c55-9a43-2f6b1b0e9c11',
  email: 'dev@example.com',
  name: 'Junior Dev',
  picture: null,
  locale: 'en',
}

const calls = {
  me: 0,
  logout: 0,
  exchange: [] as string[],
  locales: [] as string[],
  loginStates: [] as (string | null)[],
}
let logoutStatus = 204
let demoStatus = 200
let localeStatus = 200
let savedLocale = 'en'

const json = (status: number, body: unknown): Response =>
  new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })

registerEndpoint('/api/v1/auth/me', {
  method: 'GET',
  handler: (event) => {
    calls.me += 1
    if (event.headers.get('authorization') !== 'Bearer access-1') {
      return json(401, { detail: { code: 'TOKEN_INVALID', message: 'Access token is invalid' } })
    }
    return json(200, { ...USER, locale: savedLocale })
  },
})

registerEndpoint('/api/v1/auth/me', {
  method: 'PATCH',
  handler: async (event) => {
    const body = (await event.web?.request?.json()) as { locale?: string } | undefined
    calls.locales.push(body?.locale ?? '')
    if (localeStatus !== 200) {
      return json(localeStatus, { detail: { code: 'INTERNAL_ERROR', message: 'Down' } })
    }
    savedLocale = body?.locale ?? savedLocale
    return json(200, { ...USER, locale: savedLocale })
  },
})

registerEndpoint('/api/v1/auth/google/login', {
  method: 'GET',
  handler: (event) => {
    calls.loginStates.push(new URL(event.path, 'http://test').searchParams.get('state'))
    return json(200, { url: 'https://accounts.google.com/o/oauth2/auth?client_id=x' })
  },
})

registerEndpoint('/api/v1/auth/google/callback', {
  method: 'POST',
  handler: async (event) => {
    const body = (await event.web?.request?.json()) as { code?: string } | undefined
    calls.exchange.push(body?.code ?? '')
    if (body?.code !== 'google-code') {
      return json(400, { detail: { code: 'GOOGLE_AUTH_FAILED', message: 'Rejected' } })
    }
    return json(200, { access_token: 'access-1', refresh_token: 'refresh-1', token_type: 'bearer' })
  },
})

registerEndpoint('/api/v1/auth/logout', {
  method: 'POST',
  handler: (event) => {
    calls.logout += 1
    if (logoutStatus !== 204) return json(logoutStatus, { detail: 'down' })
    if (event.headers.get('authorization') !== 'Bearer access-1') {
      return json(401, { detail: { code: 'TOKEN_INVALID', message: 'Access token is invalid' } })
    }
    return new Response(null, { status: 204 })
  },
})

registerEndpoint('/api/v1/auth/demo', {
  method: 'POST',
  handler: () => {
    if (demoStatus !== 200) return json(demoStatus, { detail: 'Not Found' })
    return json(200, { access_token: 'access-1', refresh_token: 'refresh-1', token_type: 'bearer' })
  },
})

function storeTokens(access: string, refresh: string): void {
  localStorage.setItem('access_token', access)
  localStorage.setItem('refresh_token', refresh)
}

beforeEach(async () => {
  Object.assign(calls, { me: 0, logout: 0, exchange: [], locales: [], loginStates: [] })
  sessionStorage.clear()
  logoutStatus = 204
  demoStatus = 200
  localeStatus = 200
  savedLocale = 'en'
  localStorage.clear()
  useState('auth:user').value = null
  vi.mocked(navigateTo).mockClear()
  await navigateTo('/en')
  vi.mocked(navigateTo).mockClear()
})

afterEach(() => {
  localStorage.clear()
})

describe('useAuthStore', () => {
  it('starts signed out', () => {
    const auth = useAuthStore()

    expect(auth.user.value).toBeNull()
    expect(auth.isAuthenticated.value).toBe(false)
  })

  it('loads the current user with refreshUser', async () => {
    storeTokens('access-1', 'refresh-1')
    const auth = useAuthStore()

    await auth.refreshUser()

    expect(auth.user.value).toEqual(USER)
    expect(auth.isAuthenticated.value).toBe(true)
  })

  it('skips the request in refreshUser when no tokens are stored', async () => {
    const auth = useAuthStore()

    await auth.refreshUser()

    expect(calls.me).toBe(0)
    expect(auth.isAuthenticated.value).toBe(false)
  })

  it('shares the user between store instances', async () => {
    storeTokens('access-1', 'refresh-1')

    await useAuthStore().refreshUser()

    expect(useAuthStore().user.value?.email).toBe(USER.email)
  })

  it('exchanges the Google code, stores both tokens and loads the user', async () => {
    const auth = useAuthStore()

    await auth.completeLogin('google-code')

    expect(calls.exchange).toEqual(['google-code'])
    expect(localStorage.getItem('access_token')).toBe('access-1')
    expect(localStorage.getItem('refresh_token')).toBe('refresh-1')
    expect(auth.user.value?.id).toBe(USER.id)
  })

  it('saves the interface language after sign-in when it differs', async () => {
    savedLocale = 'ru'
    const auth = useAuthStore()

    await auth.completeLogin('google-code')

    expect(calls.locales).toEqual(['en'])
    expect(auth.user.value?.locale).toBe('en')
  })

  it('does not save the language after sign-in when it already matches', async () => {
    await useAuthStore().completeLogin('google-code')

    expect(calls.locales).toEqual([])
  })

  it('saves a switched language for a signed-in user', async () => {
    storeTokens('access-1', 'refresh-1')
    const auth = useAuthStore()
    await auth.refreshUser()

    await auth.syncLocale('pt')

    expect(calls.locales).toEqual(['pt'])
    expect(auth.user.value?.locale).toBe('pt')
  })

  it('saves the language when the i18n locale is switched', async () => {
    storeTokens('access-1', 'refresh-1')
    await useAuthStore().refreshUser()

    await useNuxtApp().callHook('i18n:localeSwitched', { oldLocale: 'en', newLocale: 'es' })

    await vi.waitFor(() => expect(calls.locales).toEqual(['es']))
  })

  it('ignores a failed language update', async () => {
    storeTokens('access-1', 'refresh-1')
    localeStatus = 503
    vi.spyOn(console, 'warn').mockImplementation(() => {})
    const auth = useAuthStore()
    await auth.refreshUser()

    await expect(auth.syncLocale('es')).resolves.toBeUndefined()

    expect(calls.locales).toEqual(['es'])
    expect(auth.user.value?.locale).toBe('en')
    expect(auth.isAuthenticated.value).toBe(true)
  })

  it('does not save a language while signed out', async () => {
    await useAuthStore().syncLocale('ru')

    expect(calls.locales).toEqual([])
  })

  it('rejects a code that Google did not accept and stores nothing', async () => {
    const auth = useAuthStore()

    await expect(auth.completeLogin('stale-code')).rejects.toMatchObject({
      code: 'GOOGLE_AUTH_FAILED',
    })

    expect(localStorage.getItem('access_token')).toBeNull()
    expect(auth.isAuthenticated.value).toBe(false)
  })

  it('sends the browser to the Google consent screen on signIn', async () => {
    vi.mocked(navigateTo).mockImplementationOnce(() => Promise.resolve())

    await useAuthStore().signIn()

    expect(navigateTo).toHaveBeenCalledExactlyOnceWith(
      'https://accounts.google.com/o/oauth2/auth?client_id=x',
      { external: true },
    )
  })

  it('starts sign-in with a fresh random state kept in this tab', async () => {
    vi.mocked(navigateTo)
      .mockImplementationOnce(() => Promise.resolve())
      .mockImplementationOnce(() => Promise.resolve())

    await useAuthStore().signIn()
    const first = sessionStorage.getItem(OAUTH_STATE_KEY)
    await useAuthStore().signIn()
    const second = sessionStorage.getItem(OAUTH_STATE_KEY)

    expect(first).toMatch(/^[A-Za-z0-9_-]{43}$/)
    expect(second).toMatch(/^[A-Za-z0-9_-]{43}$/)
    expect(second).not.toBe(first)
    expect(calls.loginStates).toEqual([first, second])
  })

  it('revokes the session on logout, clears local state and opens the login page', async () => {
    storeTokens('access-1', 'refresh-1')
    const auth = useAuthStore()
    await auth.refreshUser()

    await auth.logout()

    expect(calls.logout).toBe(1)
    expect(localStorage.getItem('access_token')).toBeNull()
    expect(localStorage.getItem('refresh_token')).toBeNull()
    expect(auth.user.value).toBeNull()
    expect(useRouter().currentRoute.value.path).toBe('/en/login')
  })

  it('signs out locally even when the backend cannot revoke the session', async () => {
    storeTokens('access-1', 'refresh-1')
    logoutStatus = 503
    const auth = useAuthStore()
    await auth.refreshUser()

    await auth.logout()

    expect(calls.logout).toBe(1)
    expect(localStorage.getItem('refresh_token')).toBeNull()
    expect(auth.isAuthenticated.value).toBe(false)
    expect(useRouter().currentRoute.value.path).toBe('/en/login')
  })

  it('demoSignIn stores the token pair and loads the user', async () => {
    const auth = useAuthStore()

    await auth.demoSignIn()

    expect(localStorage.getItem('access_token')).toBe('access-1')
    expect(localStorage.getItem('refresh_token')).toBe('refresh-1')
    expect(auth.user.value?.id).toBe(USER.id)
  })

  it('demoSignIn leaves tokens empty when the server refuses', async () => {
    demoStatus = 404
    const auth = useAuthStore()

    await expect(auth.demoSignIn()).rejects.toBeTruthy()

    expect(localStorage.getItem('access_token')).toBeNull()
    expect(auth.isAuthenticated.value).toBe(false)
  })
})
