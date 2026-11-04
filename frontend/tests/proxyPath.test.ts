import { describe, expect, it } from 'vitest'
import { isUnsafeProxyPath } from '~/server/utils/proxyPath'

describe('isUnsafeProxyPath', () => {
  it.each([
    '/api/v1/auth/me',
    '/api/v1/orders/9c4f7e2a-51d3-4b8e-a0f6-1d2c3b4a5e60/messages?after=2026-11-02T10%3A00%3A00Z',
    '/api/v1/public/portfolios/junior-dev-a1b2c3d4e5',
    '/api/v1/feed?stacks=vue&stacks=nuxt',
    '/api/v1/feed?q=../..',
  ])('lets %s through', (path) => {
    expect(isUnsafeProxyPath(path)).toBe(false)
  })

  it.each([
    '/api/v1/../admin',
    '/api/v1/./auth/me',
    '/api/v1/%2e%2e/admin',
    '/api/v1/%2E%2e/admin',
    '/api/v1/.%2e/admin',
    '/api/v1/%252e%252e/admin',
    '/api/v1/orders/..%2fadmin',
    '/api/v1/orders/%2f..',
    '/api/v1/orders\\..\\admin',
    '/api/v1/orders/%5c..',
    '/api/v1/orders/%zz',
  ])('rejects %s', (path) => {
    expect(isUnsafeProxyPath(path)).toBe(true)
  })
})
