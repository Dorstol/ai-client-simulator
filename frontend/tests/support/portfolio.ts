import type { Portfolio, PortfolioCase, PublicPortfolio, PublicPortfolioCase } from '~/utils/portfolio'

export const SLUG = 'junior-dev-a1b2c3d4e5'
export const CASE_ID = '5e0c1b2a-3d4f-4a5b-8c6d-7e8f9a0b1c2d'
export const CASE_ORDER_ID = '9c4f7e2a-51d3-4b8e-a0f6-1d2c3b4a5e60'

/** A reviewed case as its owner sees it (`GET /api/v1/portfolio`); override fields per test. */
export function ownerCase(overrides: Partial<PortfolioCase> = {}): PortfolioCase {
  return {
    id: CASE_ID,
    order_id: CASE_ORDER_ID,
    title: 'Landing page for Sunrise Bakery',
    brief_summary: 'One page with the menu, opening hours and a map.',
    agreed_price_cents: 12_000,
    url: 'https://sunrise.example.com/',
    total: 78,
    checklist: 40,
    communication: 24,
    deadline: 14,
    review_text: 'Marta here. The page looks lovely on my phone.',
    is_public: false,
    created_at: '2026-11-05T13:00:00Z',
    ...overrides,
  }
}

/** The same case as the public page gets it: no ids and no visibility flag. */
export function publicCase(overrides: Partial<PublicPortfolioCase> = {}): PublicPortfolioCase {
  const { id: _id, order_id: _orderId, is_public: _isPublic, ...shown } = ownerCase()
  return { ...shown, ...overrides }
}

export function portfolio(overrides: Partial<Portfolio> = {}): Portfolio {
  return { slug: SLUG, is_public: false, cases: [ownerCase()], ...overrides }
}

export function publicPortfolio(overrides: Partial<PublicPortfolio> = {}): PublicPortfolio {
  return { slug: SLUG, simulated: true, cases: [publicCase()], ...overrides }
}
