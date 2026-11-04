// @vitest-environment nuxt
import { mountSuspended, registerEndpoint } from '@nuxt/test-utils/runtime'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import ProfilePage from '~/pages/profile.vue'
import { STACK_SUGGESTIONS, type Profile } from '~/utils/profile'
import { hardcodedAttributes, leftoverText, markerMessages, readLocale } from '../support/markers'

const json = (status: number, body: unknown): Response =>
  new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })

const error = (status: number, code: string): Response =>
  json(status, { detail: { code, message: `backend says ${code}` } })

const PROFILE: Profile = {
  id: 'a3f4f1de-0c4b-4f0b-9d0c-7d8e8f7b1a10',
  user_id: '6f1c2b8e-1d8a-4c55-9a43-2f6b1b0e9c11',
  grade: 'junior_plus',
  specialty: 'web_developer',
  stacks: ['html', 'css'],
  bio: 'I build landing pages.',
  email_notifications: false,
}

const server = {
  get: (): Response => json(200, PROFILE),
  put: (body: Record<string, unknown>): Response => json(200, { ...PROFILE, ...body }),
  puts: [] as Record<string, unknown>[],
}

registerEndpoint('/api/v1/profile', { method: 'GET', handler: () => server.get() })
registerEndpoint('/api/v1/profile', {
  method: 'PUT',
  handler: async (event) => {
    const body = (await event.web?.request?.json()) as Record<string, unknown>
    server.puts.push(body)
    return server.put(body)
  },
})

async function mountProfile() {
  const page = await mountSuspended(ProfilePage, { route: '/en/profile' })
  await vi.waitFor(() => expect(page.find('form.profile__form').exists()).toBe(true))
  return page
}

type Page = Awaited<ReturnType<typeof mountProfile>>

const chips = (page: Page): string[] =>
  page.findAll('.profile__chip-label').map((chip) => chip.text())

beforeEach(() => {
  Object.assign(server, {
    get: () => json(200, PROFILE),
    put: (body: Record<string, unknown>) => json(200, { ...PROFILE, ...body }),
    puts: [],
  })
  localStorage.setItem('access_token', 'access-1')
  localStorage.setItem('refresh_token', 'refresh-1')
})

afterEach(() => {
  localStorage.clear()
  useNuxtApp().$i18n.setLocaleMessage('en', readLocale('en'))
})

describe('profile page', () => {
  it('loads the saved profile into the form', async () => {
    const page = await mountProfile()

    const checked = page.find<HTMLInputElement>('input[name="grade"]:checked')
    expect(checked.element.value).toBe('junior_plus')
    expect(chips(page)).toEqual(['html', 'css'])
    expect(page.get<HTMLTextAreaElement>('textarea[name="bio"]').element.value).toBe(PROFILE.bio)
    expect(page.get('textarea[name="bio"]').attributes('maxlength')).toBe('2000')
    expect(
      page.get<HTMLInputElement>('input[name="email_notifications"]').element.checked,
    ).toBe(false)
    expect(page.get<HTMLInputElement>('input[name="specialty"]:checked').element.value).toBe(
      'web_developer',
    )
  })

  it('starts an empty form for a first-time user', async () => {
    server.get = () => error(404, 'PROFILE_NOT_FOUND')
    const page = await mountProfile()

    expect(page.find('input[name="grade"]:checked').exists()).toBe(false)
    expect(chips(page)).toEqual([])
    expect(page.get<HTMLInputElement>('input[name="email_notifications"]').element.checked).toBe(
      true,
    )
    expect(page.find('[role="alert"]').exists()).toBe(false)
  })

  it('saves every field with PUT and confirms with a way to the feed', async () => {
    const page = await mountProfile()

    await page.get('textarea[name="bio"]').setValue('  Landing pages and small shops.  ')
    await page.get('input[name="grade"][value="junior"]').setValue(true)
    await page.get('form.profile__form').trigger('submit')

    await vi.waitFor(() => expect(page.find('.profile__saved').exists()).toBe(true))
    expect(server.puts).toEqual([
      {
        grade: 'junior',
        specialty: 'web_developer',
        stacks: ['html', 'css'],
        bio: 'Landing pages and small shops.',
        email_notifications: false,
      },
    ])
    expect(page.get('.profile__saved').attributes('role')).toBe('status')
    expect(page.get('.profile__saved').text()).toContain('Profile saved.')
    expect(page.get('.profile__saved a').attributes('href')).toBe('/en/feed')
  })

  it('keeps the confirmation until the next edit', async () => {
    const page = await mountProfile()
    await page.get('form.profile__form').trigger('submit')
    await vi.waitFor(() => expect(page.find('.profile__saved').exists()).toBe(true))

    await page.get('textarea[name="bio"]').setValue('Changed my mind.')

    expect(page.find('.profile__saved').exists()).toBe(false)
  })

  it('adds typed stacks normalized like the backend, and removes them', async () => {
    server.get = () => error(404, 'PROFILE_NOT_FOUND')
    const page = await mountProfile()
    const field = page.get('input[name="stack"]')

    await field.setValue(' Vue ')
    await field.trigger('keydown', { key: 'Enter' })
    await field.setValue('react, NUXT,vue')
    await page.get('.profile__add').trigger('click')

    expect(chips(page)).toEqual(['vue', 'react', 'nuxt'])
    expect(field.element).toHaveProperty('value', '')

    await page.get('.profile__remove[aria-label="Remove react"]').trigger('click')
    expect(chips(page)).toEqual(['vue', 'nuxt'])
  })

  it('adds a suggested stack and stops suggesting it', async () => {
    server.get = () => error(404, 'PROFILE_NOT_FOUND')
    const page = await mountProfile()

    await page.get('.profile__suggestion[data-stack="css"]').trigger('click')

    expect(chips(page)).toEqual(['css'])
    expect(page.find('.profile__suggestion[data-stack="css"]').exists()).toBe(false)
  })

  it('blocks saving without a grade or a stack and says what is missing', async () => {
    server.get = () => error(404, 'PROFILE_NOT_FOUND')
    const page = await mountProfile()

    await page.get('form.profile__form').trigger('submit')

    expect(server.puts).toEqual([])
    expect(page.get('#profile-grade-error').text()).toBe('Choose your grade.')
    expect(page.get('#profile-stacks-error').text()).toBe('Add at least one technology.')
    expect(page.get('input[name="stack"]').attributes('aria-invalid')).toBe('true')
    expect(page.get('input[name="stack"]').attributes('aria-describedby')).toContain(
      'profile-stacks-error',
    )
    expect(page.get('.profile__form-error').text()).toBe(
      'Check the highlighted fields and save again.',
    )
  })

  it('clears a field error once the field is fixed', async () => {
    server.get = () => error(404, 'PROFILE_NOT_FOUND')
    const page = await mountProfile()
    await page.get('form.profile__form').trigger('submit')

    await page.get('input[name="grade"][value="junior"]').setValue(true)

    expect(page.find('#profile-grade-error').exists()).toBe(false)
    expect(page.find('#profile-stacks-error').exists()).toBe(true)
  })

  it('reports a save the backend rejected', async () => {
    server.put = () => error(422, 'PROFILE_INVALID')
    const page = await mountProfile()

    await page.get('form.profile__form').trigger('submit')

    await vi.waitFor(() =>
      expect(page.get('.profile__form-error').text()).toBe(
        'Check the highlighted fields and save again.',
      ),
    )
    expect(page.find('.profile__saved').exists()).toBe(false)
  })

  it('reports a save that did not reach the server', async () => {
    server.put = () => error(503, 'HTTP_503')
    const page = await mountProfile()

    await page.get('form.profile__form').trigger('submit')

    await vi.waitFor(() =>
      expect(page.get('.profile__form-error').text()).toBe(
        "Couldn't save the profile. Check your connection and try again.",
      ),
    )
    expect(page.get('.profile__form-error').attributes('role')).toBe('alert')
  })

  it('offers a retry when the profile cannot load', async () => {
    server.get = () => error(503, 'HTTP_503')
    const page = await mountSuspended(ProfilePage, { route: '/en/profile' })
    await vi.waitFor(() => expect(page.find('.profile__load-error').exists()).toBe(true))
    expect(page.get('.profile__load-error').attributes('role')).toBe('alert')
    expect(page.find('form.profile__form').exists()).toBe(false)

    server.get = () => json(200, PROFILE)
    await page.get('.profile__retry').trigger('click')

    await vi.waitFor(() => expect(chips(page)).toEqual(['html', 'css']))
  })

  it('has no hardcoded text', async () => {
    useNuxtApp().$i18n.setLocaleMessage('en', markerMessages(readLocale('en')))
    const page = await mountProfile()
    await page.get('input[name="grade"][value="junior"]').setValue(true)
    await page.get('form.profile__form').trigger('submit')
    await vi.waitFor(() => expect(page.find('.profile__saved').exists()).toBe(true))
    const data = [...STACK_SUGGESTIONS, ...PROFILE.stacks]

    expect(page.text()).toContain('⟦profile.saved⟧')
    expect(leftoverText(page.text(), data)).toBe('')
    expect(hardcodedAttributes(page.element, data)).toEqual([])
  })
})
