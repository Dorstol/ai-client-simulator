// @vitest-environment nuxt
import { registerEndpoint } from '@nuxt/test-utils/runtime'
import { afterEach, describe, expect, it } from 'vitest'

const json = (status: number, body: unknown): Response =>
  new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })

registerEndpoint('/api/v1/feed', { method: 'GET', handler: () => json(200, []) })
registerEndpoint('/api/v1/profile', { method: 'GET', handler: () => json(200, {}) })

const currentPath = (): string => useRouter().currentRoute.value.path

afterEach(async () => {
  localStorage.clear()
  await navigateTo('/en')
})

describe('auth route middleware', () => {
  it.each([
    ['/en/feed', '/en/login'],
    ['/ru/feed', '/ru/login'],
    ['/es/profile', '/es/login'],
  ])('sends a guest from %s to the localized login %s', async (target, login) => {
    await navigateTo(target)

    expect(currentPath()).toBe(login)
  })

  it('lets a signed-in user open the feed and the profile', async () => {
    localStorage.setItem('access_token', 'access-1')
    localStorage.setItem('refresh_token', 'refresh-1')

    await navigateTo('/en/feed')
    expect(currentPath()).toBe('/en/feed')

    await navigateTo('/en/profile')
    expect(currentPath()).toBe('/en/profile')
  })

  it('lets a user with only a refresh token through, so the API client can renew the session', async () => {
    localStorage.setItem('refresh_token', 'refresh-1')

    await navigateTo('/pt/profile')

    expect(currentPath()).toBe('/pt/profile')
  })

  it('leaves public pages open to guests', async () => {
    await navigateTo('/en/login')

    expect(currentPath()).toBe('/en/login')
  })
})
