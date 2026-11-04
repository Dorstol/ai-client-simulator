import { createServer, request as httpRequest, type IncomingMessage } from 'node:http'
import type { AddressInfo } from 'node:net'
import { fileURLToPath } from 'node:url'
import { fetch, setup, url } from '@nuxt/test-utils/e2e'
import { afterAll, beforeEach, describe, expect, it } from 'vitest'

interface UpstreamRequest {
  method: string
  url: string
  authorization: string | undefined
  body: string
}

const received: UpstreamRequest[] = []

const PUBLIC_SLUG = 'junior-dev-a1b2c3d4e5'
const PUBLIC_PORTFOLIO = {
  slug: PUBLIC_SLUG,
  simulated: true,
  cases: [
    {
      title: 'Landing page for Sunrise Bakery',
      brief_summary: 'One page with the menu, opening hours and a map.',
      agreed_price_cents: 12_000,
      url: 'https://sunrise.example.com/',
      total: 78,
      checklist: 40,
      communication: 24,
      deadline: 14,
      review_text: 'Lovely page. <script>alert(1)</script>',
      created_at: '2026-11-05T13:00:00Z',
    },
    {
      title: 'Price list for a car wash',
      brief_summary: 'A single price table.',
      agreed_price_cents: null,
      url: 'javascript:alert(2)',
      total: 64,
      checklist: 30,
      communication: 20,
      deadline: 14,
      review_text: 'Did the job.',
      created_at: '2026-11-04T10:00:00Z',
    },
  ],
}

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
  if (request.url?.startsWith('/api/v1/public/portfolios/')) {
    const found = request.url === `/api/v1/public/portfolios/${PUBLIC_SLUG}`
    response.statusCode = found ? 200 : 404
    response.end(
      JSON.stringify(
        found
          ? PUBLIC_PORTFOLIO
          : { detail: { code: 'PORTFOLIO_NOT_FOUND', message: 'Portfolio not found' } },
      ),
    )
    return
  }
  if (request.url?.startsWith('/api/v1/auth/google/callback')) {
    response.statusCode = 302
    response.setHeader('location', 'http://frontend.test/auth/google/callback?code=c1')
    response.end()
    return
  }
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

  it.each(['/api/v1/../../internal', '/api/v1/%2e%2e/%2E%2E/internal', '/api/v1/orders/..%2f..%2f'])(
    'refuses the dot-segment path %s without calling the backend',
    async (path) => {
      // A raw request: fetch would normalize the dot segments before sending.
      const target = new URL(url('/'))
      const { status, body } = await new Promise<{ status: number; body: string }>(
        (resolve, reject) => {
          const outgoing = httpRequest(
            { host: target.hostname, port: target.port, path, method: 'GET' },
            async (response) => {
              resolve({ status: response.statusCode ?? 0, body: await readBody(response) })
            },
          )
          outgoing.on('error', reject)
          outgoing.end()
        },
      )

      expect(status).toBe(400)
      expect(JSON.parse(body)).toEqual({
        detail: { code: 'INVALID_PATH', message: 'The request path is not allowed' },
      })
      expect(received).toEqual([])
    },
  )

  it("passes the backend's redirect to the browser instead of following it", async () => {
    const { status, location } = await redirectOf('/api/v1/auth/google/callback?code=c1&state=s')

    expect(status).toBe(302)
    expect(location).toBe('http://frontend.test/auth/google/callback?code=c1')
    expect(received.map((request) => request.url)).toEqual([
      '/api/v1/auth/google/callback?code=c1&state=s',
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

type Attributes = Record<string, string>

/** The attributes of every `<tag ...>` in `html`. */
function tagsOf(html: string, tag: string): Attributes[] {
  return [...html.matchAll(new RegExp(`<${tag}\\b([^>]*)>`, 'g'))].map(([, raw]) =>
    Object.fromEntries(
      [...(raw ?? '').matchAll(/([\w:-]+)="([^"]*)"/g)].map(([, name, value]) => [name, value]),
    ),
  )
}

const metaContent = (html: string, key: string): string | undefined =>
  tagsOf(html, 'meta').find((meta) => meta.name === key || meta.property === key)?.content

const decode = (text: string): string =>
  text
    .replaceAll('&quot;', '"')
    .replaceAll('&#39;', "'")
    .replaceAll('&lt;', '<')
    .replaceAll('&gt;', '>')
    .replaceAll('&amp;', '&')

// Public portfolios are shared with employers, so crawlers and link previews must get the cases,
// the simulator notice and the localized head in the first HTML response.
describe('public portfolio page, rendered on the server', () => {
  const BASE = 'http://localhost:3000'

  it('renders the published cases and the simulator notice into the HTML', async () => {
    const response = await fetch(`/ru/p/${PUBLIC_SLUG}`)
    const html = await response.text()

    expect(response.status).toBe(200)
    expect(html).toContain('Landing page for Sunrise Bakery')
    expect(html).toContain('Price list for a car wash')
    expect(decode(html)).toContain('Эти проекты выполнены в симуляторе.')
    expect(html).toContain('Lovely page. &lt;script&gt;alert(1)&lt;/script&gt;')
    expect(html).not.toContain('<script>alert(1)</script>')
    expect(html).not.toContain('href="javascript:')
    expect(received).toEqual([
      {
        method: 'GET',
        url: `/api/v1/public/portfolios/${PUBLIC_SLUG}`,
        authorization: undefined,
        body: '',
      },
    ])
  })

  it('has a localized title, description and link-preview tags', async () => {
    const html = await (await fetch(`/ru/p/${PUBLIC_SLUG}`)).text()

    expect(tagsOf(html, 'html')[0]?.lang).toBe('ru-RU')
    expect(decode(html.match(/<title>([^<]*)<\/title>/)?.[1] ?? '')).toBe(
      'Учебное портфолио – Симулятор фриланса',
    )
    const description = decode(metaContent(html, 'description') ?? '')
    expect(description).toContain('2 учебных проекта')
    expect(description).toContain('Клиенты — симуляция.')
    expect(decode(metaContent(html, 'og:title') ?? '')).toBe('Учебное портфолио')
    expect(decode(metaContent(html, 'og:description') ?? '')).toBe(description)
    expect(metaContent(html, 'og:type')).toBe('profile')
    expect(decode(metaContent(html, 'og:site_name') ?? '')).toBe('Симулятор фриланса')
    expect(metaContent(html, 'og:url')).toBe(`${BASE}/ru/p/${PUBLIC_SLUG}`)
    expect(metaContent(html, 'og:locale')).toBe('ru_RU')
    expect(metaContent(html, 'twitter:card')).toBe('summary')
    expect(metaContent(html, 'robots')).toBe('index, follow')
  })

  it('links every language version, the default one and the canonical address', async () => {
    const html = await (await fetch(`/es/p/${PUBLIC_SLUG}`)).text()

    const links = tagsOf(html, 'link')
    const alternates = Object.fromEntries(
      links.filter((link) => link.rel === 'alternate').map((link) => [link.hreflang, link.href]),
    )
    expect(alternates).toEqual({
      'x-default': `${BASE}/en/p/${PUBLIC_SLUG}`,
      ru: `${BASE}/ru/p/${PUBLIC_SLUG}`,
      'ru-RU': `${BASE}/ru/p/${PUBLIC_SLUG}`,
      en: `${BASE}/en/p/${PUBLIC_SLUG}`,
      'en-US': `${BASE}/en/p/${PUBLIC_SLUG}`,
      es: `${BASE}/es/p/${PUBLIC_SLUG}`,
      'es-ES': `${BASE}/es/p/${PUBLIC_SLUG}`,
      pt: `${BASE}/pt/p/${PUBLIC_SLUG}`,
      'pt-BR': `${BASE}/pt/p/${PUBLIC_SLUG}`,
    })
    expect(links.filter((link) => link.rel === 'canonical').map((link) => link.href)).toEqual([
      `${BASE}/es/p/${PUBLIC_SLUG}`,
    ])
    expect(decode(html.match(/<title>([^<]*)<\/title>/)?.[1] ?? '')).toBe(
      'Portafolio de práctica – Simulador de freelance',
    )
  })

  it('answers 404 and keeps crawlers away from a portfolio that is not public', async () => {
    const response = await fetch('/en/p/nobody-0000000000')
    const html = await response.text()

    expect(response.status).toBe(404)
    expect(html).toContain('Portfolio not found')
    expect(metaContent(html, 'robots')).toBe('noindex')
  })
})
