import { ApiError, type ApiClient } from '~/utils/api'

/** Mirrors the backend `PortfolioCaseResponse` (`GET /api/v1/portfolio`). */
export interface PortfolioCase {
  id: string
  order_id: string
  title: string
  brief_summary: string
  agreed_price_cents: number | null
  url: string
  total: number
  checklist: number
  communication: number
  deadline: number
  review_text: string
  is_public: boolean
  created_at: string
}

/** Mirrors the backend `PortfolioResponse`; `slug` is null until the first case exists. */
export interface Portfolio {
  slug: string | null
  is_public: boolean
  cases: PortfolioCase[]
}

/** Mirrors the backend `PublicPortfolioCase`: nothing that identifies the account or the order. */
export type PublicPortfolioCase = Omit<PortfolioCase, 'id' | 'order_id' | 'is_public'>

/** Mirrors the backend `PublicPortfolioResponse` (`GET /api/v1/public/portfolios/{slug}`). */
export interface PublicPortfolio {
  slug: string
  simulated: boolean
  cases: PublicPortfolioCase[]
}

export type PublicPortfolioResult =
  | { kind: 'found'; portfolio: PublicPortfolio }
  | { kind: 'not-found' }

export type VisibilityErrorKind = 'notFound' | 'network' | 'generic'

const MAX_SLUG_LENGTH = 80

export function isOwnerCase(item: PortfolioCase | PublicPortfolioCase): item is PortfolioCase {
  const fields = item as Partial<PortfolioCase>
  return typeof fields.id === 'string' && typeof fields.is_public === 'boolean'
}

/**
 * The address to link to, or null when it is not a plain http(s) URL. The delivered URL is
 * user input shown to anyone on the public page, so `javascript:` and the like never become links.
 */
export function webUrl(raw: string): string | null {
  let parsed: URL
  try {
    parsed = new URL(raw)
  } catch {
    return null
  }
  return parsed.protocol === 'http:' || parsed.protocol === 'https:' ? parsed.href : null
}

/** Backend slugs are a slugified name, a dash and a random hex suffix (`portfolio/service.py`). */
export function isPortfolioSlug(slug: string): boolean {
  return slug.length <= MAX_SLUG_LENGTH && /^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(slug)
}

export function visibilityErrorKind(error: unknown): VisibilityErrorKind {
  if (!(error instanceof ApiError)) return 'generic'
  if (error.code === 'PORTFOLIO_CASE_NOT_FOUND') return 'notFound'
  if (error.code === 'NETWORK_ERROR') return 'network'
  return 'generic'
}

/** Loads a public page anonymously, so it renders the same on the server and for any visitor. */
export async function loadPublicPortfolio(
  api: ApiClient,
  slug: string,
): Promise<PublicPortfolioResult> {
  // A slug the backend could never have issued would only turn into some other API path.
  if (!isPortfolioSlug(slug)) return { kind: 'not-found' }
  try {
    const portfolio = await api.request<PublicPortfolio>(`/public/portfolios/${slug}`, {
      auth: false,
      authRedirect: false,
    })
    return { kind: 'found', portfolio }
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return { kind: 'not-found' }
    throw error
  }
}
