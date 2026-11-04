// @vitest-environment nuxt
import { registerEndpoint } from '@nuxt/test-utils/runtime'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useApi } from '~/composables/useApi'
import { ApiError } from '~/utils/api'

interface Session {
  access: string
  refresh: string
  generation: number
  refreshCalls: number
  resourceCalls: string[]
}

const session: Session = {
  access: 'access-1',
  refresh: 'refresh-1',
  generation: 1,
  refreshCalls: 0,
  resourceCalls: [],
}

const json = (status: number, body: unknown): Response =>
  new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })

registerEndpoint('/api/v1/orders/demo', {
  method: 'GET',
  handler: (event) => {
    const authorization = event.headers.get('authorization') ?? ''
    session.resourceCalls.push(authorization)
    if (authorization !== `Bearer ${session.access}`) {
      return json(401, { detail: { code: 'TOKEN_INVALID', message: 'Access token is invalid' } })
    }
    return json(200, { id: 'demo', title: 'Landing page' })
  },
})

registerEndpoint('/api/v1/auth/refresh', {
  method: 'POST',
  handler: async (event) => {
    session.refreshCalls += 1
    const body = (await event.web?.request?.json()) as { refresh_token?: string } | undefined
    if (body?.refresh_token !== session.refresh) {
      return json(401, { detail: { code: 'REFRESH_INVALID', message: 'Refresh token is invalid' } })
    }
    session.generation += 1
    session.access = `access-${session.generation}`
    session.refresh = `refresh-${session.generation}`
    return json(200, {
      access_token: session.access,
      refresh_token: session.refresh,
      token_type: 'bearer',
    })
  },
})

function storeTokens(access: string, refresh: string): void {
  localStorage.setItem('access_token', access)
  localStorage.setItem('refresh_token', refresh)
}

beforeEach(async () => {
  Object.assign(session, {
    access: 'access-1',
    refresh: 'refresh-1',
    generation: 1,
    refreshCalls: 0,
    resourceCalls: [],
  })
  localStorage.clear()
  await navigateTo('/en')
})

afterEach(() => {
  localStorage.clear()
  vi.restoreAllMocks()
})

describe('useApi', () => {
  it('still times out a request that carries its own abort signal', async () => {
    storeTokens('access-1', 'refresh-1')
    // $fetch ignores its own timeout when a signal is passed; the client adds a 15 s one.
    const timeout = vi.spyOn(AbortSignal, 'timeout')
    const raw = vi.spyOn(globalThis.$fetch, 'raw')
    const caller = new AbortController()

    await useApi('/orders/demo', { signal: caller.signal })

    expect(timeout).toHaveBeenCalledWith(15_000)
    const sent = raw.mock.calls[0]?.[1]?.signal
    expect(sent).toBeInstanceOf(AbortSignal)
    expect(sent).not.toBe(caller.signal)
    expect(sent?.aborted).toBe(false)
    caller.abort()
    expect(sent?.aborted).toBe(true)
  })

  it('leaves a request without a signal to the fetch timeout', async () => {
    storeTokens('access-1', 'refresh-1')
    const raw = vi.spyOn(globalThis.$fetch, 'raw')

    await useApi('/orders/demo')

    expect(raw.mock.calls[0]?.[1]).toMatchObject({ timeout: 15_000, signal: undefined })
  })

  it('sends the stored access token as a Bearer header', async () => {
    storeTokens('access-1', 'refresh-1')

    const order = await useApi<{ id: string }>('/orders/demo')

    expect(order.id).toBe('demo')
    expect(session.resourceCalls).toEqual(['Bearer access-1'])
  })

  it('retries once after a 401 with the refresh token and stores the rotated pair', async () => {
    storeTokens('expired-access', 'refresh-1')

    const order = await useApi<{ id: string }>('/orders/demo')

    expect(order.id).toBe('demo')
    expect(session.refreshCalls).toBe(1)
    expect(session.resourceCalls).toEqual(['Bearer expired-access', 'Bearer access-2'])
    expect(localStorage.getItem('access_token')).toBe('access-2')
    expect(localStorage.getItem('refresh_token')).toBe('refresh-2')
  })

  it('clears tokens and redirects to the localized login when the refresh fails', async () => {
    storeTokens('expired-access', 'revoked-refresh')

    const error = await useApi('/orders/demo').catch((caught: unknown) => caught)

    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({ status: 401, code: 'TOKEN_INVALID' })
    expect(localStorage.getItem('access_token')).toBeNull()
    expect(localStorage.getItem('refresh_token')).toBeNull()
    expect(useRouter().currentRoute.value.path).toBe('/en/login')
  })

  it('stays on the page when the caller opts out of the login redirect', async () => {
    storeTokens('expired-access', 'revoked-refresh')

    await useApi('/orders/demo', { authRedirect: false }).catch(() => undefined)

    expect(localStorage.getItem('access_token')).toBeNull()
    expect(useRouter().currentRoute.value.path).toBe('/en')
  })

  it('refreshes once for concurrent requests that hit a 401', async () => {
    storeTokens('expired-access', 'refresh-1')

    const orders = await Promise.all([
      useApi<{ id: string }>('/orders/demo'),
      useApi<{ id: string }>('/orders/demo'),
    ])

    expect(orders.map((order) => order.id)).toEqual(['demo', 'demo'])
    expect(session.refreshCalls).toBe(1)
    expect(localStorage.getItem('refresh_token')).toBe('refresh-2')
  })
})
