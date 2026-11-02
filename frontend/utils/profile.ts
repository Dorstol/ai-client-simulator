import { normalizeStackList } from '~/utils/feed'

export const GRADES = ['junior', 'junior_plus'] as const
export type Grade = (typeof GRADES)[number]

export const SPECIALTIES = ['web_developer'] as const
export type Specialty = (typeof SPECIALTIES)[number]

/** Quick picks for the stack field; any other technology can be typed in. */
export const STACK_SUGGESTIONS = [
  'html',
  'css',
  'javascript',
  'typescript',
  'react',
  'vue',
  'nuxt',
  'tailwind',
] as const

/** Mirrors the backend `ProfileResponse` (`GET /api/v1/profile`). */
export interface Profile {
  id: string
  user_id: string
  grade: Grade
  specialty: Specialty
  stacks: string[]
  bio: string
  email_notifications: boolean
}

/** Mirrors the backend `ProfileUpdate` (`PUT /api/v1/profile`). */
export interface ProfileUpdate {
  grade: Grade
  specialty: Specialty
  stacks: string[]
  bio: string
  email_notifications: boolean
}

export interface ProfileForm {
  grade: Grade | null
  specialty: Specialty
  stacks: string[]
  bio: string
  email_notifications: boolean
}

export type ProfileFieldError = 'gradeRequired' | 'stacksRequired'

export interface ProfileErrors {
  grade?: ProfileFieldError
  stacks?: ProfileFieldError
}

export function emptyProfileForm(): ProfileForm {
  return {
    grade: null,
    specialty: 'web_developer',
    stacks: [],
    bio: '',
    email_notifications: true,
  }
}

export function profileToForm(profile: Profile): ProfileForm {
  return {
    grade: profile.grade,
    specialty: profile.specialty,
    stacks: [...profile.stacks],
    bio: profile.bio,
    email_notifications: profile.email_notifications,
  }
}

/** Adds one or more comma-separated stacks, normalized the way the backend stores them. */
export function addStacks(current: string[], raw: string): string[] {
  const added = normalizeStackList(raw).filter((stack) => !current.includes(stack))
  return added.length > 0 ? [...current, ...added] : current
}

export function validateProfile(form: ProfileForm): ProfileErrors {
  const errors: ProfileErrors = {}
  if (form.grade === null) errors.grade = 'gradeRequired'
  if (form.stacks.length === 0) errors.stacks = 'stacksRequired'
  return errors
}

/** Call only for a form that passed `validateProfile`. */
export function toProfileUpdate(form: ProfileForm): ProfileUpdate {
  if (form.grade === null) throw new Error('A grade is required before saving the profile')
  return {
    grade: form.grade,
    specialty: form.specialty,
    stacks: [...form.stacks],
    bio: form.bio.trim(),
    email_notifications: form.email_notifications,
  }
}
