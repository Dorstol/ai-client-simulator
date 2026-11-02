import { describe, expect, it } from 'vitest'
import {
  EMPTY_FILTERS,
  difficultyKey,
  filtersFromRouteQuery,
  filtersToApiQuery,
  filtersToRouteQuery,
  hasActiveFilters,
  type FeedFilterState,
} from '~/utils/feed'

const FULL: FeedFilterState = {
  stacks: ['html', 'css'],
  budgetMin: 50,
  budgetMax: 200,
  maxDeadlineDays: 7,
  difficulty: 'easy',
}

describe('filtersToApiQuery', () => {
  it('sends nothing for empty filters', () => {
    expect(filtersToApiQuery(EMPTY_FILTERS)).toEqual({})
  })

  it('maps every filter onto the backend query params, with the budget in cents', () => {
    expect(filtersToApiQuery(FULL)).toEqual({
      stacks: 'html,css',
      budget_min: 5000,
      budget_max: 20000,
      max_deadline_days: 7,
      difficulty: 'easy',
    })
  })

  it('sends a zero lower budget bound instead of dropping it', () => {
    expect(filtersToApiQuery({ ...EMPTY_FILTERS, budgetMin: 0 })).toEqual({ budget_min: 0 })
  })
})

describe('filtersToRouteQuery / filtersFromRouteQuery', () => {
  it('round-trips a full filter set through the page URL', () => {
    const query = filtersToRouteQuery(FULL)

    expect(query).toEqual({
      stacks: 'html,css',
      budget_from: '50',
      budget_to: '200',
      deadline: '7',
      difficulty: 'easy',
    })
    expect(filtersFromRouteQuery(query)).toEqual(FULL)
  })

  it('omits unset filters from the URL', () => {
    expect(filtersToRouteQuery(EMPTY_FILTERS)).toEqual({})
  })

  it('normalizes stacks from the URL: trimmed, lowercase, unique, no blanks', () => {
    expect(filtersFromRouteQuery({ stacks: ' HTML, css,,html ' }).stacks).toEqual(['html', 'css'])
  })

  it('ignores malformed values instead of sending them to the backend', () => {
    expect(
      filtersFromRouteQuery({
        budget_from: '-5',
        budget_to: 'cheap',
        deadline: '0',
        difficulty: 'hard',
      }),
    ).toEqual(EMPTY_FILTERS)
  })

  it('ignores a deadline that is not one of the offered options', () => {
    expect(filtersFromRouteQuery({ deadline: '5' }).maxDeadlineDays).toBeNull()
  })

  it('drops an inverted budget range, which the backend would reject', () => {
    const filters = filtersFromRouteQuery({ budget_from: '300', budget_to: '100' })

    expect(filters.budgetMin).toBeNull()
    expect(filters.budgetMax).toBeNull()
  })

  it('takes the first value when a param is repeated', () => {
    expect(filtersFromRouteQuery({ difficulty: ['medium', 'easy'] }).difficulty).toBe('medium')
  })
})

describe('hasActiveFilters', () => {
  it.each<[string, Partial<FeedFilterState>]>([
    ['stacks', { stacks: ['vue'] }],
    ['a lower budget bound of zero', { budgetMin: 0 }],
    ['an upper budget bound', { budgetMax: 10 }],
    ['a deadline', { maxDeadlineDays: 3 }],
    ['a difficulty', { difficulty: 'medium' }],
  ])('is true with %s', (_, patch) => {
    expect(hasActiveFilters({ ...EMPTY_FILTERS, ...patch })).toBe(true)
  })

  it('is false for empty filters', () => {
    expect(hasActiveFilters(EMPTY_FILTERS)).toBe(false)
  })
})

describe('difficultyKey', () => {
  it.each([
    ['easy', 'easy'],
    ['medium', 'medium'],
    ['hard', 'unknown'],
    ['', 'unknown'],
  ])('maps %j to %j', (value, expected) => {
    expect(difficultyKey(value)).toBe(expected)
  })
})
