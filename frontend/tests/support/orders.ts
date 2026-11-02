import type { ChatMessage, Order, Review } from '~/utils/order'

export const ORDER_ID = '9c4f7e2a-51d3-4b8e-a0f6-1d2c3b4a5e60'

/** An order whose terms the client has just agreed to; override fields per test. */
export function order(overrides: Partial<Order> = {}): Order {
  return {
    id: ORDER_ID,
    user_id: '6f1c2b8e-1d8a-4c55-9a43-2f6b1b0e9c11',
    library_order_id: '0b9a5c1e-7d1f-4f3a-9a52-3c7e2d0f6a11',
    status: 'agreed',
    client_name: 'Marta Kowalska',
    title: 'Landing page for Sunrise Bakery',
    brief: 'One page with the menu, opening hours and a map.\nThe owner checks it on her phone first.',
    agreed_price_cents: 12_000,
    agreed_deadline_days: 3,
    agreed_scope: 'One responsive page: menu, hours, map.',
    deadline_at: null,
    delivered_url: null,
    repo_url: null,
    declared_stack: null,
    delivered_at: null,
    fail_reason: null,
    created_at: '2026-11-02T08:00:00Z',
    ...overrides,
  }
}

/** An order without terms yet. */
export function negotiatingOrder(overrides: Partial<Order> = {}): Order {
  return order({
    status: 'negotiating',
    agreed_price_cents: null,
    agreed_deadline_days: null,
    agreed_scope: null,
    ...overrides,
  })
}

let sequence = 0

export function message(overrides: Partial<ChatMessage> = {}): ChatMessage {
  sequence += 1
  return {
    id: `00000000-0000-4000-8000-${String(sequence).padStart(12, '0')}`,
    role: 'client',
    content: 'Hello! Happy to work with you.',
    deliver_at: '2026-11-02T09:00:00Z',
    ...overrides,
  }
}

export function review(overrides: Partial<Review> = {}): Review {
  return {
    id: '1a2b3c4d-0000-4000-8000-000000000001',
    order_id: ORDER_ID,
    total: 78,
    checklist: 40,
    communication: 24,
    deadline: 14,
    fail_reason: null,
    strengths: ['Asked about the opening hours early'],
    gaps: ['The map is not keyboard accessible'],
    review_text: 'Marta here. The page looks lovely on my phone.',
    reviewed_at: '2026-11-05T13:00:00Z',
    ...overrides,
  }
}

export const json = (status: number, body: unknown): Response =>
  new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })

export const apiError = (status: number, code: string, message = `backend says ${code}`): Response =>
  json(status, { detail: { code, message } })
