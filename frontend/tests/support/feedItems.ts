import type { FeedItem } from '~/utils/feed'

export const NOW = new Date('2026-11-02T10:00:00Z')

export function feedItem(overrides: Partial<FeedItem> = {}): FeedItem {
  return {
    library_order_id: '0b9a5c1e-7d1f-4f3a-9a52-3c7e2d0f6a11',
    title: 'Landing page for Sunrise Bakery',
    description: 'One page with the menu, opening hours and a map.',
    brief:
      'One page with the menu, opening hours and a map.\nThe owner checks it on her phone first.',
    stacks: ['html', 'css', 'javascript'],
    difficulty: 'easy',
    budget_min_cents: 10_000,
    budget_max_cents: 15_000,
    deadline_days: 3,
    competition: {
      response_count: 7,
      lowest_bid_cents: 4_500,
      viewers_now: 4,
      client_online: true,
      client_waiting_until: '2026-11-02T18:00:00Z',
    },
    posted_at: '2026-11-02T08:00:00Z',
    simulated: true,
    ...overrides,
  }
}

export function competition(overrides: Partial<FeedItem['competition']>): FeedItem['competition'] {
  return { ...feedItem().competition, ...overrides }
}
