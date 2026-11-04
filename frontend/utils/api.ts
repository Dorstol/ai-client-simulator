import { isTokenPair, type TokenStore } from '~/utils/tokens'

export type HttpMethod = 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'

export type QueryValue = string | number | boolean | null | undefined

export type Query = Record<string, QueryValue | readonly QueryValue[]>

export interface ApiOptions {
  method?: HttpMethod
  body?: object
  query?: Query
  /** Attach the stored access token and refresh it on a 401. Defaults to true. */
  auth?: boolean
  /** Send the user to the login page when the session cannot be renewed. Defaults to true. */
  authRedirect?: boolean
  headers?: Record<string, string>
  signal?: AbortSignal
}

export interface TransportRequest {
  method: HttpMethod
  body: object | undefined
  query: Query | undefined
  headers: Record<string, string>
  signal: AbortSignal | undefined
}

export interface TransportResponse {
  status: number
  data: unknown
}

/** Performs one HTTP exchange. Resolves for every HTTP status; rejects only on network failure. */
export type Transport = (path: string, request: TransportRequest) => Promise<TransportResponse>

export interface AuthFailure {
  redirect: boolean
}

export interface ApiClientDeps {
  transport: Transport
  tokens: TokenStore
  onAuthFailure: (failure: AuthFailure) => void | Promise<void>
}

export interface ApiClient {
  request<T>(path: string, opts?: ApiOptions): Promise<T>
}

/**
 * The backend reports every error as `{"detail": {"code": "...", "message": "..."}}`: domain
 * codes, VALIDATION_ERROR (with `errors`) and INTERNAL_ERROR. A bare FastAPI 422 list is still
 * read as VALIDATION_ERROR.
 */
export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly detail: unknown

  constructor(status: number, code: string, message: string, detail?: unknown, cause?: unknown) {
    super(message, cause === undefined ? undefined : { cause })
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.detail = detail
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

export function toApiError({ status, data }: TransportResponse): ApiError {
  const detail = isRecord(data) ? data.detail : undefined
  if (isRecord(detail) && typeof detail.code === 'string' && typeof detail.message === 'string') {
    return new ApiError(status, detail.code, detail.message, detail)
  }
  if (status === 422) return new ApiError(status, 'VALIDATION_ERROR', 'Invalid request', detail)
  return new ApiError(status, `HTTP_${status}`, `Request failed with status ${status}`, detail)
}

const isSuccess = (status: number): boolean => status >= 200 && status < 300

export function createApiClient({ transport, tokens, onAuthFailure }: ApiClientDeps): ApiClient {
  let inFlightRefresh: Promise<string | null> | null = null

  async function send(path: string, opts: ApiOptions, token: string | null) {
    const headers: Record<string, string> = { Accept: 'application/json', ...opts.headers }
    if (token) headers.Authorization = `Bearer ${token}`
    try {
      return await transport(path, {
        method: opts.method ?? 'GET',
        body: opts.body,
        query: opts.query,
        headers,
        signal: opts.signal,
      })
    } catch (error) {
      if (opts.signal?.aborted) throw error
      throw new ApiError(0, 'NETWORK_ERROR', 'Network request failed', undefined, error)
    }
  }

  // Resolves to the new access token, or null when the backend rejected the refresh token.
  // Transient failures (network, 5xx) reject instead, so the session survives them.
  async function renewTokens(): Promise<string | null> {
    const refreshToken = tokens.readRefresh()
    if (!refreshToken) return null
    const response = await send(
      '/auth/refresh',
      { method: 'POST', body: { refresh_token: refreshToken } },
      null,
    )
    if (isSuccess(response.status) && isTokenPair(response.data)) {
      tokens.write(response.data)
      return response.data.access_token
    }
    if (response.status >= 500) throw toApiError(response)
    return null
  }

  // The backend rotates refresh tokens and rejects a reused one, so concurrent 401s must share
  // a single refresh, and a 401 for an already-replaced token must reuse its replacement.
  function tokenAfterRejection(rejected: string | null): Promise<string | null> {
    const current = tokens.readAccess()
    if (current !== null && current !== rejected) return Promise.resolve(current)
    inFlightRefresh ??= renewTokens().finally(() => {
      inFlightRefresh = null
    })
    return inFlightRefresh
  }

  async function failAuthentication(response: TransportResponse, opts: ApiOptions): Promise<never> {
    tokens.clear()
    await onAuthFailure({ redirect: opts.authRedirect ?? true })
    throw toApiError(response)
  }

  async function request<T>(path: string, opts: ApiOptions = {}): Promise<T> {
    const auth = opts.auth ?? true
    const token = auth ? tokens.readAccess() : null
    let response = await send(path, opts, token)
    if (auth && response.status === 401) {
      const renewed = await tokenAfterRejection(token)
      if (renewed === null) return failAuthentication(response, opts)
      response = await send(path, opts, renewed)
      if (response.status === 401) return failAuthentication(response, opts)
    }
    if (!isSuccess(response.status)) throw toApiError(response)
    return response.data as T
  }

  return { request }
}
