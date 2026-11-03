// @vitest-environment nuxt
import { mountSuspended } from '@nuxt/test-utils/runtime'
import { afterEach, describe, expect, it, vi } from 'vitest'
import DefaultLayout from '~/layouts/default.vue'

const USER = {
  id: '6f1c2b8e-1d8a-4c55-9a43-2f6b1b0e9c11',
  email: 'dev@example.com',
  name: 'Junior Dev',
  picture: null,
  locale: 'en',
}

afterEach(() => {
  useState('auth:user').value = null
})

describe('default layout navigation', () => {
  it('links a signed-in user to the localized feed, portfolio and profile', async () => {
    useState('auth:user').value = USER
    const layout = await mountSuspended(DefaultLayout, { route: '/ru/feed' })

    await vi.waitFor(() => expect(layout.find('nav.mainnav').exists()).toBe(true))
    const links = layout.findAll('nav.mainnav a')
    expect(links.map((link) => link.attributes('href'))).toEqual([
      '/ru/feed',
      '/ru/portfolio',
      '/ru/profile',
    ])
    expect(links.map((link) => link.text())).toEqual(['Заказы', 'Портфолио', 'Профиль'])
  })

  it('shows no app navigation to a guest', async () => {
    const layout = await mountSuspended(DefaultLayout, { route: '/en/login' })

    expect(layout.find('nav.mainnav').exists()).toBe(false)
  })
})
