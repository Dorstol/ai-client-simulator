import type { LocationQuery } from 'vue-router'
import { ApiError, type Query } from '~/utils/api'

export const DIFFICULTIES = ['easy', 'medium'] as const

export type Difficulty = (typeof DIFFICULTIES)[number]

/** Stripe and label variant; anything the backend adds later renders as a neutral `unknown`. */
export type DifficultyKey = Difficulty | 'unknown'

/** Mirrors the backend `Competition` schema. Every field is invented by the simulator. */
export interface Competition {
  response_count: number
  lowest_bid_cents: number
  viewers_now: number
  client_online: boolean
  client_waiting_until: string | null
}

/** Mirrors the backend `FeedItem` (`GET /api/v1/feed`). */
export interface FeedItem {
  library_order_id: string
  title: string
  description: string
  /** The client's full brief, exactly as the order will have it after applying. */
  brief: string
  stacks: string[]
  difficulty: string
  budget_min_cents: number
  budget_max_cents: number
  deadline_days: number
  competition: Competition
  posted_at: string
  simulated: true
}

/** Budgets are whole currency units in the UI and the page URL, cents on the wire. */
export interface FeedFilterState {
  stacks: string[]
  budgetMin: number | null
  budgetMax: number | null
  maxDeadlineDays: number | null
  difficulty: Difficulty | null
}

export const EMPTY_FILTERS: Readonly<FeedFilterState> = Object.freeze({
  stacks: [],
  budgetMin: null,
  budgetMax: null,
  maxDeadlineDays: null,
  difficulty: null,
})

export const DEADLINE_OPTIONS = [1, 3, 7, 14, 30] as const

/** Why the feed is empty: no profile yet, filters too narrow, or nothing left for the profile. */
export type EmptyFeedReason = 'no-profile' | 'filtered' | 'exhausted'

export const FEED_PAGE_SIZE = 20

const isDifficulty = (value: unknown): value is Difficulty =>
  DIFFICULTIES.some((difficulty) => difficulty === value)

export function difficultyKey(value: string): DifficultyKey {
  return isDifficulty(value) ? value : 'unknown'
}

export function normalizeStackList(raw: string): string[] {
  const cleaned = raw.split(',').map((stack) => stack.trim().toLowerCase())
  return [...new Set(cleaned.filter((stack) => stack !== ''))]
}

export function hasActiveFilters(filters: FeedFilterState): boolean {
  return (
    filters.stacks.length > 0 ||
    filters.budgetMin !== null ||
    filters.budgetMax !== null ||
    filters.maxDeadlineDays !== null ||
    filters.difficulty !== null
  )
}

export function filtersToApiQuery(filters: FeedFilterState): Query {
  const query: Query = {}
  if (filters.stacks.length > 0) query.stacks = filters.stacks.join(',')
  if (filters.budgetMin !== null) query.budget_min = filters.budgetMin * 100
  if (filters.budgetMax !== null) query.budget_max = filters.budgetMax * 100
  if (filters.maxDeadlineDays !== null) query.max_deadline_days = filters.maxDeadlineDays
  if (filters.difficulty !== null) query.difficulty = filters.difficulty
  return query
}

export function filtersToRouteQuery(filters: FeedFilterState): Record<string, string> {
  const query: Record<string, string> = {}
  if (filters.stacks.length > 0) query.stacks = filters.stacks.join(',')
  if (filters.budgetMin !== null) query.budget_from = String(filters.budgetMin)
  if (filters.budgetMax !== null) query.budget_to = String(filters.budgetMax)
  if (filters.maxDeadlineDays !== null) query.deadline = String(filters.maxDeadlineDays)
  if (filters.difficulty !== null) query.difficulty = filters.difficulty
  return query
}

function firstValue(value: LocationQuery[string] | undefined): string | null {
  const first = Array.isArray(value) ? value[0] : value
  return typeof first === 'string' ? first : null
}

function wholeAmount(value: string | null): number | null {
  return value !== null && /^\d{1,9}$/.test(value) ? Number(value) : null
}

/** Reads filters from the page URL, dropping anything the backend would reject. */
export function filtersFromRouteQuery(query: LocationQuery): FeedFilterState {
  const stacks = normalizeStackList(firstValue(query.stacks) ?? '')
  let budgetMin = wholeAmount(firstValue(query.budget_from))
  let budgetMax = wholeAmount(firstValue(query.budget_to))
  if (budgetMin !== null && budgetMax !== null && budgetMin > budgetMax) {
    budgetMin = null
    budgetMax = null
  }
  const deadline = wholeAmount(firstValue(query.deadline))
  const difficulty = firstValue(query.difficulty)
  return {
    stacks,
    budgetMin,
    budgetMax,
    maxDeadlineDays: DEADLINE_OPTIONS.find((days) => days === deadline) ?? null,
    difficulty: isDifficulty(difficulty) ? difficulty : null,
  }
}

export type ApplyErrorKind =
  | 'profileRequired'
  | 'quotaExceeded'
  | 'alreadyTaken'
  | 'parallelLimit'
  | 'unavailable'
  | 'network'
  | 'unknown'

const APPLY_ERROR_CODES: Record<string, ApplyErrorKind> = {
  ORDER_PROFILE_REQUIRED: 'profileRequired',
  QUOTA_EXCEEDED: 'quotaExceeded',
  ORDER_ALREADY_TAKEN: 'alreadyTaken',
  ORDER_PARALLEL_LIMIT_REACHED: 'parallelLimit',
  ORDER_LIBRARY_UNAVAILABLE: 'unavailable',
  LIBRARY_ORDER_NOT_FOUND: 'unavailable',
  NETWORK_ERROR: 'network',
}

/** Maps a failed `POST /api/v1/orders` onto the message the order panel shows. */
export function applyErrorKind(error: unknown): ApplyErrorKind {
  if (!(error instanceof ApiError)) return 'unknown'
  return APPLY_ERROR_CODES[error.code] ?? 'unknown'
}
