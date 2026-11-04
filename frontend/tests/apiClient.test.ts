import { beforeEach, describe, expect, it, vi } from 'vitest'
import {
  ApiError,
  createApiClient,
  type ApiClient,
  type AuthFailure,
  type Transport,
  type TransportRequest,
  type TransportResponse,
} from '~/utils/api'
import { createTokenStore, type TokenStore } from '~/utils/tokens'

class MemoryStorage implements Storage {
  private items = new Map<string, string>()
  get length(): number {
    return this.items.size
  }
  clear(): void {
    this.items.clear()
  }
  getItem(key: string): string | null {
    return this.items.get(key) ?? null
  }
  key(index: number): string | null {
    return [...this.items.keys()][index] ?? null
  }
  removeItem(key: string): void {
    this.items.delete(key)
  }
  setItem(key: string, value: string): void {
    this.items.set(key, value)
  }
}

interface Call {
  path: string
  authorization: string | null
}

const unauthorized = (code: string): TransportResponse => ({
  status: 401,
  data: { detail: { code, message: 'Unauthorized' } },
})

// Mirrors the backend: one valid access/refresh pair at a time, refresh rotates both and
// rejects any refresh token that is no longer current.
class FakeBackend {
  access = 'access-1'
  refresh = 'refresh-1'
  generation = 1
  calls: Call[] = []
  refreshCalls = 0
  refreshResponse: (() => TransportResponse | Promise<TransportResponse>) | null = null
  resourceGate: Promise<void> | null = null
  alwaysRejectResources = false

  transport: Transport = async (path: string, request: TransportRequest) => {
    const authorization = request.headers.Authorization ?? null
    this.calls.push({ path, authorization })
    if (path === '/auth/refresh') return this.handleRefresh(request)
    const accepted = authorization === `Bearer ${this.access}` && !this.alwaysRejectResources
    if (path === '/slow' && this.resourceGate) await this.resourceGate
    if (!accepted) return unauthorized('TOKEN_INVALID')
    return { status: 200, data: { path, method: request.method } }
  }

  private async handleRefresh(request: TransportRequest): Promise<TransportResponse> {
    this.refreshCalls += 1
    await Promise.resolve()
    if (this.refreshResponse) return this.refreshResponse()
    const body = request.body as { refresh_token?: string } | undefined
    if (body?.refresh_token !== this.refresh) return unauthorized('REFRESH_INVALID')
    this.generation += 1
    this.access = `access-${this.generation}`
    this.refresh = `refresh-${this.generation}`
    return {
      status: 200,
      data: { access_token: this.access, refresh_token: this.refresh, token_type: 'bearer' },
    }
  }

  resourceCalls(path: string): Call[] {
    return this.calls.filter((call) => call.path === path)
  }
}

let backend: FakeBackend
let storage: MemoryStorage
let tokens: TokenStore
let onAuthFailure: ReturnType<typeof vi.fn<(failure: AuthFailure) => void>>
let client: ApiClient

function signIn(access: string, refresh: string): void {
  tokens.write({ access_token: access, refresh_token: refresh, token_type: 'bearer' })
}

beforeEach(() => {
  backend = new FakeBackend()
  storage = new MemoryStorage()
  tokens = createTokenStore(() => storage)
  onAuthFailure = vi.fn<(failure: AuthFailure) => void>()
  client = createApiClient({ transport: backend.transport, tokens, onAuthFailure })
})

describe('createApiClient', () => {
  it('sends the stored access token as a Bearer header', async () => {
    signIn('access-1', 'refresh-1')

    await client.request('/me')

    expect(backend.calls).toEqual([{ path: '/me', authorization: 'Bearer access-1' }])
  })

  it('sends no Authorization header when auth is off', async () => {
    signIn('access-1', 'refresh-1')

    await expect(client.request('/public', { auth: false })).rejects.toBeInstanceOf(ApiError)

    expect(backend.calls).toEqual([{ path: '/public', authorization: null }])
    expect(backend.refreshCalls).toBe(0)
  })

  it('retries once with rotated tokens after a 401', async () => {
    signIn('expired-access', 'refresh-1')

    const result = await client.request<{ path: string }>('/orders')

    expect(result).toEqual({ path: '/orders', method: 'GET' })
    expect(backend.calls).toEqual([
      { path: '/orders', authorization: 'Bearer expired-access' },
      { path: '/auth/refresh', authorization: null },
      { path: '/orders', authorization: 'Bearer access-2' },
    ])
    expect(tokens.readAccess()).toBe('access-2')
    expect(tokens.readRefresh()).toBe('refresh-2')
    expect(onAuthFailure).not.toHaveBeenCalled()
  })

  it('clears tokens and reports the failure when the refresh is rejected', async () => {
    signIn('expired-access', 'revoked-refresh')

    const error = await client.request('/orders').catch((caught: unknown) => caught)

    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({ status: 401, code: 'TOKEN_INVALID' })
    expect(tokens.readAccess()).toBeNull()
    expect(tokens.readRefresh()).toBeNull()
    expect(storage.length).toBe(0)
    expect(onAuthFailure).toHaveBeenCalledExactlyOnceWith({ redirect: true })
    expect(backend.resourceCalls('/orders')).toHaveLength(1)
  })

  it('does not refresh when no refresh token is stored', async () => {
    const error = await client.request('/orders').catch((caught: unknown) => caught)

    expect(error).toMatchObject({ status: 401 })
    expect(backend.refreshCalls).toBe(0)
    expect(onAuthFailure).toHaveBeenCalledExactlyOnceWith({ redirect: true })
  })

  it('passes the redirect preference to the failure handler', async () => {
    signIn('expired-access', 'revoked-refresh')

    await client.request('/me', { authRedirect: false }).catch(() => undefined)

    expect(onAuthFailure).toHaveBeenCalledExactlyOnceWith({ redirect: false })
  })

  it('shares one refresh across concurrent 401s', async () => {
    signIn('expired-access', 'refresh-1')

    const results = await Promise.all([
      client.request<{ path: string }>('/a'),
      client.request<{ path: string }>('/b'),
      client.request<{ path: string }>('/c'),
    ])

    expect(results.map((result) => result.path)).toEqual(['/a', '/b', '/c'])
    expect(backend.refreshCalls).toBe(1)
    expect(tokens.readRefresh()).toBe('refresh-2')
    expect(onAuthFailure).not.toHaveBeenCalled()
  })

  it('reuses tokens rotated by another call instead of refreshing again', async () => {
    signIn('expired-access', 'refresh-1')
    let release: () => void = () => undefined
    backend.resourceGate = new Promise((resolve) => {
      release = resolve
    })

    const slow = client.request<{ path: string }>('/slow')
    await client.request('/fast')
    release()
    const result = await slow

    expect(result.path).toBe('/slow')
    expect(backend.refreshCalls).toBe(1)
    expect(backend.resourceCalls('/slow').map((call) => call.authorization)).toEqual([
      'Bearer expired-access',
      'Bearer access-2',
    ])
  })

  it('gives up after one retry when the fresh token is rejected too', async () => {
    signIn('expired-access', 'refresh-1')
    backend.alwaysRejectResources = true

    const error = await client.request('/orders').catch((caught: unknown) => caught)

    expect(error).toMatchObject({ status: 401, code: 'TOKEN_INVALID' })
    expect(backend.resourceCalls('/orders')).toHaveLength(2)
    expect(backend.refreshCalls).toBe(1)
    expect(tokens.readAccess()).toBeNull()
    expect(onAuthFailure).toHaveBeenCalledOnce()
  })

  it('keeps the session when the refresh endpoint is down', async () => {
    signIn('expired-access', 'refresh-1')
    backend.refreshResponse = () => ({ status: 503, data: null })

    const error = await client.request('/orders').catch((caught: unknown) => caught)

    expect(error).toMatchObject({ status: 503, code: 'HTTP_503' })
    expect(tokens.readAccess()).toBe('expired-access')
    expect(tokens.readRefresh()).toBe('refresh-1')
    expect(onAuthFailure).not.toHaveBeenCalled()
  })

  it('keeps the session when the refresh request fails on the network', async () => {
    signIn('expired-access', 'refresh-1')
    backend.refreshResponse = () => Promise.reject(new TypeError('fetch failed'))

    const error = await client.request('/orders').catch((caught: unknown) => caught)

    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({ status: 0, code: 'NETWORK_ERROR' })
    expect(tokens.readRefresh()).toBe('refresh-1')
    expect(onAuthFailure).not.toHaveBeenCalled()
  })

  it.each([
    {
      name: 'the backend error code and message',
      response: { status: 409, data: { detail: { code: 'ORDER_TAKEN', message: 'Taken' } } },
      expected: { status: 409, code: 'ORDER_TAKEN', message: 'Taken' },
    },
    {
      name: 'the unified validation envelope',
      response: {
        status: 422,
        data: {
          detail: {
            code: 'VALIDATION_ERROR',
            message: 'The request is invalid',
            errors: [{ loc: ['body', 'text'], msg: 'String should have at most 3000 characters' }],
          },
        },
      },
      expected: { status: 422, code: 'VALIDATION_ERROR', message: 'The request is invalid' },
    },
    {
      name: 'the unified internal error envelope',
      response: {
        status: 500,
        data: { detail: { code: 'INTERNAL_ERROR', message: 'Something went wrong on our side' } },
      },
      expected: { status: 500, code: 'INTERNAL_ERROR' },
    },
    {
      name: 'a validation error for a FastAPI 422 list (older backends)',
      response: { status: 422, data: { detail: [{ loc: ['body', 'code'], msg: 'missing' }] } },
      expected: { status: 422, code: 'VALIDATION_ERROR' },
    },
    {
      name: 'a status-based code for an unknown body',
      response: { status: 500, data: 'Internal Server Error' },
      expected: { status: 500, code: 'HTTP_500' },
    },
  ])('surfaces $name as a typed ApiError', async ({ response, expected }) => {
    const failing = createApiClient({
      transport: async () => response,
      tokens,
      onAuthFailure,
    })

    const error = await failing.request('/x', { auth: false }).catch((caught: unknown) => caught)

    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject(expected)
  })

  it('keeps the raw detail on the error', async () => {
    const detail = [{ loc: ['body', 'code'], msg: 'missing' }]
    const failing = createApiClient({
      transport: async () => ({ status: 422, data: { detail } }),
      tokens,
      onAuthFailure,
    })

    const error = await failing.request('/x', { auth: false }).catch((caught: unknown) => caught)

    expect((error as ApiError).detail).toEqual(detail)
  })

  it('passes method, body and query through to the transport', async () => {
    const transport = vi.fn<Transport>(async () => ({ status: 204, data: undefined }))
    const recording = createApiClient({ transport, tokens, onAuthFailure })

    const result = await recording.request('/orders', {
      method: 'POST',
      body: { library_order_id: 'abc' },
      query: { stack: ['vue', 'css'], limit: 20 },
      auth: false,
    })

    expect(result).toBeUndefined()
    expect(transport).toHaveBeenCalledWith('/orders', {
      method: 'POST',
      body: { library_order_id: 'abc' },
      query: { stack: ['vue', 'css'], limit: 20 },
      headers: { Accept: 'application/json' },
      signal: undefined,
    })
  })
})

describe('createTokenStore', () => {
  it('reads nothing when storage is unavailable', () => {
    const unavailable = createTokenStore(() => null)

    unavailable.write({ access_token: 'a', refresh_token: 'r', token_type: 'bearer' })

    expect(unavailable.readAccess()).toBeNull()
    expect(unavailable.readRefresh()).toBeNull()
  })

  it('treats a throwing storage as empty', () => {
    const throwing = createTokenStore(() => {
      throw new DOMException('denied', 'SecurityError')
    })

    expect(throwing.readAccess()).toBeNull()
    expect(() => throwing.clear()).not.toThrow()
  })
})
