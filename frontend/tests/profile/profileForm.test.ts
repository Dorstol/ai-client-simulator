import { describe, expect, it } from 'vitest'
import {
  addStacks,
  PROFILE_LIMITS,
  emptyProfileForm,
  profileToForm,
  toProfileUpdate,
  validateProfile,
  type Profile,
} from '~/utils/profile'

const PROFILE: Profile = {
  id: 'a3f4f1de-0c4b-4f0b-9d0c-7d8e8f7b1a10',
  user_id: '6f1c2b8e-1d8a-4c55-9a43-2f6b1b0e9c11',
  grade: 'junior_plus',
  specialty: 'web_developer',
  stacks: ['html', 'css'],
  bio: 'I build landing pages.',
  email_notifications: false,
}

describe('profile form', () => {
  it('starts a new profile with no grade, no stacks and email notifications on', () => {
    expect(emptyProfileForm()).toEqual({
      grade: null,
      specialty: 'web_developer',
      stacks: [],
      bio: '',
      email_notifications: true,
    })
  })

  it('loads every editable field from the saved profile', () => {
    expect(profileToForm(PROFILE)).toEqual({
      grade: 'junior_plus',
      specialty: 'web_developer',
      stacks: ['html', 'css'],
      bio: 'I build landing pages.',
      email_notifications: false,
    })
  })

  it('builds the PUT body with every field the backend expects', () => {
    expect(toProfileUpdate(profileToForm(PROFILE))).toEqual({
      grade: 'junior_plus',
      specialty: 'web_developer',
      stacks: ['html', 'css'],
      bio: 'I build landing pages.',
      email_notifications: false,
    })
  })

  it('trims the bio before saving', () => {
    const form = { ...profileToForm(PROFILE), bio: '  hi  ' }

    expect(toProfileUpdate(form).bio).toBe('hi')
  })
})

describe('addStacks', () => {
  it('normalizes like the backend: trimmed, lowercase, unique', () => {
    expect(addStacks(['html'], ' CSS ')).toEqual(['html', 'css'])
    expect(addStacks(['html'], 'HTML')).toEqual(['html'])
  })

  it('splits a comma-separated entry and skips blanks', () => {
    expect(addStacks([], 'vue, , Nuxt,vue')).toEqual(['vue', 'nuxt'])
  })

  it('respects the backend limits: at most 20 stacks of at most 50 characters', () => {
    const twenty = Array.from({ length: 20 }, (_, index) => `s${index}`)
    expect(addStacks(twenty, 'one-more')).toBe(twenty)
    expect(addStacks(['html'], `${'x'.repeat(51)}, css`)).toEqual(['html', 'css'])
    expect(addStacks(twenty.slice(0, 19), 'a, b')).toEqual([...twenty.slice(0, 19), 'a'])
    expect(PROFILE_LIMITS).toEqual({ stacks: 20, stack: 50, bio: 2000 })
  })

  it('keeps the list unchanged for a blank entry', () => {
    const stacks = ['html']

    expect(addStacks(stacks, '  ,  ')).toBe(stacks)
  })
})

describe('validateProfile', () => {
  it('accepts a profile with a grade and at least one stack', () => {
    expect(validateProfile(profileToForm(PROFILE))).toEqual({})
  })

  it('requires a grade and a stack, as the backend does', () => {
    expect(validateProfile(emptyProfileForm())).toEqual({
      grade: 'gradeRequired',
      stacks: 'stacksRequired',
    })
  })
})
