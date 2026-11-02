import { createServer, type IncomingMessage } from 'node:http'
import type { AddressInfo } from 'node:net'
import { fileURLToPath } from 'node:url'
import { fetch, setup } from '@nuxt/test-utils/e2e'
import { afterAll, beforeEach, describe, expect, it } from 'vitest'

interface UpstreamRequest {
  method: string
  url: string
  authorization: string | undefined
  body: string
}

const received: UpstreamRequest[] = []

async function readBody(request: IncomingMessage): Promise<string> {
  const chunks: Buffer[] = []
  for await (const chunk of request) chunks.push(chunk as Buffer)
  return Buffer.concat(chunks).toString('utf8')
}

// Stands in for the FastAPI backend behind the Nitro proxy.
const upstream = createServer(async (request, response) => {
  const body = await readBody(request)
  received.push({
    method: request.method ?? '',
    url: request.url ?? '',
    authorization: request.headers.authorization,
    body,
  })
  response.setHeader('content-type', 'application/json')
  if (request.url?.startsWith('/api/v1/auth/me')) {
    response.statusCode = 401
    response.end(JSON.stringify({ detail: { code: 'TOKEN_INVALID', message: 'Invalid' } }))
    return
  }
  response.statusCode = 200
  response.end(JSON.stringify({ echoed: body }))
})
await new Promise<void>((resolve) => upstream.listen(0, '127.0.0.1', resolve))
const upstreamUrl = `http://127.0.0.1:${(upstream.address() as AddressInfo).port}`

await setup({
  rootDir: fileURLToPath(new URL('..', import.meta.url)),
  server: true,
  env: { NUXT_BACKEND_URL: upstreamUrl },
})

afterAll(() => {
  upstream.close()
})

beforeEach(() => {
  received.length = 0
})

async function redirectOf(path: string, headers: Record<string, string> = {}) {
  const response = await fetch(path, { redirect: 'manual', headers })
  return { status: response.status, location: response.headers.get('location') }
}

// The backend sends Google's code to the unprefixed `{FRONTEND_URL}/auth/google/callback`,
// while every page lives under a locale prefix.
describe('unprefixed OAuth callback', () => {
  it('forwards the code and state to the localized callback page', async () => {
    const { status, location } = await redirectOf('/auth/google/callback?code=4%2F0Ab&state=s1')

    expect(status).toBe(302)
    expect(location).toBe('/en/auth/google/callback?code=4%2F0Ab&state=s1')
  })

  it('uses the remembered interface language', async () => {
    const { location } = await redirectOf('/auth/google/callback?code=c', {
      cookie: 'i18n_redirected=es',
      'accept-language': 'ru',
    })

    expect(location).toBe('/es/auth/google/callback?code=c')
  })

  it('falls back to the browser language', async () => {
    const { location } = await redirectOf('/auth/google/callback?code=c', {
      'accept-language': 'pt-BR,pt;q=0.9',
    })

    expect(location).toBe('/pt/auth/google/callback?code=c')
  })

  it('still serves the localized callback page itself', async () => {
    const response = await fetch('/ru/auth/google/callback?code=c')

    expect(response.status).toBe(200)
  })
})

describe('API proxy', () => {
  it('forwards path, query and Bearer token to the backend set at runtime', async () => {
    const response = await fetch('/api/v1/auth/me?probe=1', {
      headers: { authorization: 'Bearer access-1' },
    })

    expect(response.status).toBe(401)
    expect(await response.json()).toEqual({
      detail: { code: 'TOKEN_INVALID', message: 'Invalid' },
    })
    expect(received).toEqual([
      { method: 'GET', url: '/api/v1/auth/me?probe=1', authorization: 'Bearer access-1', body: '' },
    ])
  })

  it('forwards a JSON body', async () => {
    const response = await fetch('/api/v1/auth/refresh', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ refresh_token: 'refresh-1' }),
    })

    expect(await response.json()).toEqual({ echoed: '{"refresh_token":"refresh-1"}' })
    expect(received[0]?.method).toBe('POST')
  })
})
