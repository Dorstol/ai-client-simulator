import { ApiError } from '~/utils/api'
import { splitCountdown } from '~/utils/format'

/** Mirrors the backend `OrderStatus`. */
export type OrderStatus =
  | 'applied'
  | 'negotiating'
  | 'agreed'
  | 'in_progress'
  | 'delivered'
  | 'reviewed'
  | 'failed'
  | 'expired'

/** Mirrors the backend `FailReason`. */
export type FailReason = 'lost_to_competitor' | 'stack_mismatch' | 'expired'

/** Mirrors the backend `OrderResponse` (`GET /api/v1/orders/{id}`). */
export interface Order {
  id: string
  user_id: string
  library_order_id: string
  status: OrderStatus
  client_name: string
  title: string
  brief: string
  agreed_price_cents: number | null
  agreed_deadline_days: number | null
  agreed_scope: string | null
  deadline_at: string | null
  delivered_url: string | null
  repo_url: string | null
  declared_stack: string[] | null
  delivered_at: string | null
  fail_reason: FailReason | null
  created_at: string
}

export type MessageRole = 'user' | 'client' | 'system'

/** Mirrors the backend `MessageResponse` (`GET /api/v1/orders/{id}/messages`). */
export interface ChatMessage {
  id: string
  role: MessageRole
  content: string
  deliver_at: string
}

/** Mirrors the backend `ReviewResponse` (`GET /api/v1/orders/{id}/review`). */
export interface Review {
  id: string
  order_id: string
  total: number
  checklist: number
  communication: number
  deadline: number
  fail_reason: FailReason | null
  strengths: string[]
  gaps: string[]
  review_text: string
  reviewed_at: string
}

/** Maximum points per part of the grade (backend `review/grading.py`). */
export const SCORE_PARTS = [
  { key: 'checklist', max: 50 },
  { key: 'communication', max: 30 },
  { key: 'deadline', max: 20 },
] as const

export const SCORE_MAX = 100

/** Backend `chat/schemas.py` MAX_MESSAGE_CHARS. */
export const MAX_MESSAGE_CHARS = 1500

/** Backend `DeliveryCreate` field limits. */
export const DELIVERY_LIMITS = { url: 2048, repo: 2048, stack: 200 } as const

const CHAT_OPEN: readonly OrderStatus[] = ['applied', 'negotiating', 'agreed', 'in_progress']
const TERMINAL: readonly OrderStatus[] = ['reviewed', 'failed', 'expired']

/** Statuses in which the backend accepts new chat messages. */
export const isChatOpen = (status: OrderStatus): boolean => CHAT_OPEN.includes(status)

/** Nothing changes on the server any more: no messages, no status changes. */
export const isTerminal = (status: OrderStatus): boolean => TERMINAL.includes(status)

export function hasTerms(order: Order): boolean {
  return (
    order.agreed_price_cents !== null &&
    order.agreed_deadline_days !== null &&
    order.agreed_scope !== null &&
    order.agreed_scope.trim() !== ''
  )
}

/** `POST /orders/{id}/confirm` succeeds only for an agreed order with terms. */
export function canConfirm(order: Order): boolean {
  return order.status === 'agreed' && hasTerms(order)
}

export function canDeliver(order: Order): boolean {
  return order.status === 'in_progress' && order.deadline_at !== null
}

export interface DeadlineState {
  overdue: boolean
  days: number
  clock: string
}

/**
 * Time left until `deadlineMs`, or time late after it, in whole seconds rounded up. It is overdue
 * only strictly after the deadline, and one late millisecond already reads as a late second,
 * the same way the backend grades lateness.
 */
export function deadlineState(deadlineMs: number, nowMs: number): DeadlineState {
  const remaining = deadlineMs - nowMs
  const seconds = Math.ceil(Math.abs(remaining) / 1000)
  const { days, clock } = splitCountdown(seconds * 1000)
  return { overdue: remaining < 0, days, clock }
}

/** Delay until 1 ms after the displayed second next changes, so the countdown never lags. */
export function msUntilNextTick(deadlineMs: number, nowMs: number): number {
  const rest = (((deadlineMs - nowMs) % 1000) + 1000) % 1000
  return rest + 1
}

/** How far a slow local clock may lag the server before a delivered message is held back. */
export const CLOCK_SKEW_TOLERANCE_MS = 60_000

/**
 * The API already hides messages whose `deliver_at` is still ahead; this also holds back one
 * that arrives early, while the user's own messages always show at once.
 */
export function isDelivered(message: ChatMessage, nowMs: number): boolean {
  if (message.role === 'user') return true
  return Date.parse(message.deliver_at) <= nowMs + CLOCK_SKEW_TOLERANCE_MS
}

/** Union by id (the incoming copy wins), in delivery order; ties keep their arrival order. */
export function mergeMessages(
  current: readonly ChatMessage[],
  incoming: readonly ChatMessage[],
): ChatMessage[] {
  const byId = new Map<string, ChatMessage>()
  for (const message of current) byId.set(message.id, message)
  for (const message of incoming) byId.set(message.id, message)
  return [...byId.values()].sort((a, b) => Date.parse(a.deliver_at) - Date.parse(b.deliver_at))
}

export const TRACK_STEPS = [
  'applied',
  'negotiating',
  'agreed',
  'in_progress',
  'delivered',
  'reviewed',
] as const satisfies readonly OrderStatus[]

export interface TrackProgress {
  /** Index in TRACK_STEPS of the last step the order reached. */
  reached: number
  outcome: 'failed' | 'expired' | null
}

export function trackProgress(order: Order): TrackProgress {
  if (order.status !== 'failed' && order.status !== 'expired') {
    return { reached: TRACK_STEPS.indexOf(order.status), outcome: null }
  }
  // A closed order keeps the traces of how far it got.
  let reached = 0
  if (order.delivered_at !== null) reached = 4
  else if (order.deadline_at !== null) reached = 3
  else if (hasTerms(order)) reached = 2
  return { reached, outcome: order.status }
}

export type ConfirmErrorKind = 'notAgreed' | 'changed' | 'notFound' | 'network' | 'unknown'

const CONFIRM_ERROR_CODES: Record<string, ConfirmErrorKind> = {
  ORDER_TERMS_NOT_AGREED: 'notAgreed',
  ORDER_INVALID_TRANSITION: 'changed',
  ORDER_NOT_FOUND: 'notFound',
  NETWORK_ERROR: 'network',
}

export function confirmErrorKind(error: unknown): ConfirmErrorKind {
  if (!(error instanceof ApiError)) return 'unknown'
  return CONFIRM_ERROR_CODES[error.code] ?? 'unknown'
}

export type SendErrorKind = 'closed' | 'limit' | 'invalid' | 'network' | 'unknown'

const SEND_ERROR_CODES: Record<string, SendErrorKind> = {
  CHAT_CLOSED: 'closed',
  CHAT_LIMIT_REACHED: 'limit',
  CHAT_MESSAGE_INVALID: 'invalid',
  VALIDATION_ERROR: 'invalid',
  NETWORK_ERROR: 'network',
}

export function sendErrorKind(error: unknown): SendErrorKind {
  if (!(error instanceof ApiError)) return 'unknown'
  return SEND_ERROR_CODES[error.code] ?? 'unknown'
}

export type DeliverField = 'url' | 'repo' | 'stack'

export type DeliverErrorKind =
  | 'unsafeUrl'
  | 'repo'
  | 'stack'
  | 'notAllowed'
  | 'windowClosed'
  | 'notFound'
  | 'invalid'
  | 'network'
  | 'api'
  | 'unknown'

export interface DeliverFailure {
  kind: DeliverErrorKind
  /** The input the message belongs to; null for a form-level message. */
  field: DeliverField | null
  /** The order changed on the server, so the page should reload it. */
  stale: boolean
  /** The backend's own message, shown only for a code this client does not know. */
  apiMessage: string | null
}

const DELIVER_ERRORS: Record<string, Omit<DeliverFailure, 'apiMessage'>> = {
  UNSAFE_URL: { kind: 'unsafeUrl', field: 'url', stale: false },
  DELIVERY_INVALID_REPO_URL: { kind: 'repo', field: 'repo', stale: false },
  DELIVERY_DECLARED_STACK_INVALID: { kind: 'stack', field: 'stack', stale: false },
  DELIVERY_NOT_ALLOWED: { kind: 'notAllowed', field: null, stale: true },
  DELIVERY_WINDOW_CLOSED: { kind: 'windowClosed', field: null, stale: true },
  ORDER_NOT_FOUND: { kind: 'notFound', field: null, stale: true },
  VALIDATION_ERROR: { kind: 'invalid', field: null, stale: false },
  NETWORK_ERROR: { kind: 'network', field: null, stale: false },
  // The backend's generic 500 message adds nothing to the form's own "try again" text.
  INTERNAL_ERROR: { kind: 'unknown', field: null, stale: false },
}

const API_MESSAGE_LIMIT = 300

/** The message of a domain error body `{"detail": {"code", "message"}}`, never a synthesized one. */
function backendMessage(error: ApiError): string | null {
  const detail = error.detail
  if (typeof detail !== 'object' || detail === null || Array.isArray(detail)) return null
  const message = (detail as Record<string, unknown>).message
  if (typeof message !== 'string') return null
  const trimmed = message.trim()
  return trimmed === '' ? null : trimmed.slice(0, API_MESSAGE_LIMIT)
}

/** Maps a failed `POST /orders/{id}/deliver` onto the field and message the form shows. */
export function deliverFailure(error: unknown): DeliverFailure {
  if (!(error instanceof ApiError)) {
    return { kind: 'unknown', field: null, stale: false, apiMessage: null }
  }
  const known = DELIVER_ERRORS[error.code]
  if (known) return { ...known, apiMessage: null }
  const apiMessage = backendMessage(error)
  return apiMessage
    ? { kind: 'api', field: null, stale: false, apiMessage }
    : { kind: 'unknown', field: null, stale: false, apiMessage: null }
}

/** The order is gone or the session ended: polling it again cannot succeed. */
export function isFatalPollError(error: unknown): boolean {
  return error instanceof ApiError && (error.status === 401 || error.status === 404)
}
