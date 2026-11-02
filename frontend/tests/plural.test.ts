import { describe, expect, it } from 'vitest'
import { russianPlural } from '~~/shared/plural'

describe('russianPlural', () => {
  // Messages list the forms as "one | few | many": 1 отклик, 2 отклика, 5 откликов.
  it.each([
    [1, 0],
    [21, 0],
    [2, 1],
    [4, 1],
    [22, 1],
    [0, 2],
    [5, 2],
    [11, 2],
    [12, 2],
    [111, 2],
  ])('picks form index for %i', (count, index) => {
    expect(russianPlural(count, 3)).toBe(index)
  })

  it('uses the two-form rule when a message has only two forms', () => {
    expect(russianPlural(1, 2)).toBe(0)
    expect(russianPlural(5, 2)).toBe(1)
  })

  it('returns the only form of a single-form message', () => {
    expect(russianPlural(7, 1)).toBe(0)
  })
})
