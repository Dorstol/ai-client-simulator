import { describe, expect, it, vi } from 'vitest'
import { ApiError, type ApiClient, type ApiOptions } from '~/utils/api'
import {
  isOwnerCase,
  isPortfolioSlug,
  loadPublicPortfolio,
  visibilityErrorKind,
  webUrl,
} from '~/utils/portfolio'
import { ownerCase, publicCase, publicPortfolio, SLUG } from '../support/portfolio'

describe('webUrl', () => {
  it.each([
    ['https://sunrise.example.com/', 'https://sunrise.example.com/'],
    ['http://sunrise.example.com/menu?x=1#map', 'http://sunrise.example.com/menu?x=1#map'],
    ['HTTPS://Sunrise.Example.com', 'https://sunrise.example.com/'],
    ['  https://sunrise.example.com/  ', 'https://sunrise.example.com/'],
  ])('keeps the web address %s as %s', (raw, href) => {
    expect(webUrl(raw)).toBe(href)
  })

  it.each([
    'javascript:alert(1)',
    'JavaScript:alert(document.cookie)',
    ' javascript:alert(1)',
    'java\tscript:alert(1)',
    'data:text/html,<script>alert(1)</script>',
    'vbscript:msgbox(1)',
    'file:///etc/passwd',
    'ftp://example.com/',
    '//evil.example.com/',
    '/relative/path',
    'not a url',
    '',
  ])('refuses %j', (raw) => {
    expect(webUrl(raw)).toBeNull()
  })
})

describe('isPortfolioSlug', () => {
  it.each(['junior-dev-a1b2c3d4e5', 'freelancer-0123456789', 'a'])('accepts %s', (slug) => {
    expect(isPortfolioSlug(slug)).toBe(true)
  })

  it.each(['', '..', '../portfolio', 'a/b', 'Junior-Dev', '-lead', 'trail-', 'a--b', 'a'.repeat(81)])(
    'rejects %j',
    (slug) => {
      expect(isPortfolioSlug(slug)).toBe(false)
    },
  )
})

describe('isOwnerCase', () => {
  it('tells an owner case from a public one', () => {
    expect(isOwnerCase(ownerCase())).toBe(true)
    expect(isOwnerCase(publicCase())).toBe(false)
  })
})

describe('visibilityErrorKind', () => {
  it.each([
    [new ApiError(404, 'PORTFOLIO_CASE_NOT_FOUND', 'Portfolio case not found'), 'notFound'],
    [new ApiError(0, 'NETWORK_ERROR', 'Network request failed'), 'network'],
    [new ApiError(500, 'HTTP_500', 'Request failed with status 500'), 'generic'],
    [new ApiError(422, 'VALIDATION_ERROR', 'Invalid request'), 'generic'],
    [new Error('boom'), 'generic'],
  ] as const)('maps %o to %s', (error, kind) => {
    expect(visibilityErrorKind(error)).toBe(kind)
  })
})

describe('loadPublicPortfolio', () => {
  function client(respond: (path: string, opts?: ApiOptions) => Promise<unknown>) {
    const request = vi.fn(respond)
    return { api: { request } as unknown as ApiClient, request }
  }

  it('asks the public endpoint without credentials and returns what it found', async () => {
    const portfolio = publicPortfolio()
    const { api, request } = client(async () => portfolio)

    await expect(loadPublicPortfolio(api, SLUG)).resolves.toEqual({ kind: 'found', portfolio })

    expect(request).toHaveBeenCalledWith(`/public/portfolios/${SLUG}`, {
      auth: false,
      authRedirect: false,
    })
  })

  it('reads a 404 as a portfolio that is not there', async () => {
    const { api } = client(async () => {
      throw new ApiError(404, 'PORTFOLIO_NOT_FOUND', 'Portfolio not found')
    })

    await expect(loadPublicPortfolio(api, SLUG)).resolves.toEqual({ kind: 'not-found' })
  })

  it('does not ask the backend for a slug it could never have issued', async () => {
    const { api, request } = client(async () => publicPortfolio())

    await expect(loadPublicPortfolio(api, '../portfolio')).resolves.toEqual({ kind: 'not-found' })
    expect(request).not.toHaveBeenCalled()
  })

  it('passes other failures on', async () => {
    const failure = new ApiError(503, 'HTTP_503', 'Request failed with status 503')
    const { api } = client(async () => {
      throw failure
    })

    await expect(loadPublicPortfolio(api, SLUG)).rejects.toBe(failure)
  })
})
