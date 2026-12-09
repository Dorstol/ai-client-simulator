import { useApiClient } from '~/composables/useApi'
import { useCurrentUser, type AuthUser } from '~/composables/useCurrentUser'
import { ApiError } from '~/utils/api'
import { createOAuthState, rememberOAuthState } from '~/utils/oauthState'
import { isTokenPair, tokenStore } from '~/utils/tokens'

export type AuthStatus = 'idle' | 'loading' | 'ready'

// A composable over `useState` instead of a Pinia store, so the app needs no extra dependency.
// Call it from setup; the returned functions keep working after `await`.
export function useAuthStore() {
  const nuxtApp = useNuxtApp()
  const api = useApiClient()
  const user = useCurrentUser()
  const status = useState<AuthStatus>('auth:status', () => 'idle')
  const isAuthenticated = computed(() => user.value !== null)

  async function refreshUser(): Promise<void> {
    if (tokenStore.readAccess() === null && tokenStore.readRefresh() === null) {
      user.value = null
      status.value = 'ready'
      return
    }
    status.value = 'loading'
    try {
      user.value = await api.request<AuthUser>('/auth/me', { authRedirect: false })
    } catch (error) {
      if (!(error instanceof ApiError && error.status === 401)) throw error
      user.value = null
    } finally {
      status.value = 'ready'
    }
  }

  async function signIn(): Promise<void> {
    // The callback page only exchanges a code that comes back with this tab's state (CSRF).
    const state = createOAuthState()
    rememberOAuthState(state)
    const { url } = await api.request<{ url: string }>('/auth/google/login', {
      auth: false,
      query: { state },
    })
    await nuxtApp.runWithContext(() => navigateTo(url, { external: true }))
  }

  async function completeLogin(code: string): Promise<void> {
    const pair = await api.request<unknown>('/auth/google/callback', {
      method: 'POST',
      body: { code },
      auth: false,
    })
    await startSession(pair)
  }

  /** Signs in as the shared demo account; the backend offers this only in dev. */
  async function demoSignIn(): Promise<void> {
    const pair = await api.request<unknown>('/auth/demo', { method: 'POST', auth: false })
    await startSession(pair)
  }

  async function startSession(pair: unknown): Promise<void> {
    if (!isTokenPair(pair)) throw new ApiError(502, 'INVALID_TOKEN_RESPONSE', 'Malformed token pair')
    tokenStore.write(pair)
    await refreshUser()
    await syncLocale(nuxtApp.$i18n.locale.value)
  }

  /** Saves the interface language on the account (emails and the simulated client use it).
   * Best effort: a failure leaves the session and the page untouched. */
  async function syncLocale(locale: string): Promise<void> {
    if (user.value === null || user.value.locale === locale) return
    try {
      user.value = await api.request<AuthUser>('/auth/me', {
        method: 'PATCH',
        body: { locale },
        authRedirect: false,
      })
    } catch (error) {
      console.warn('[auth] could not save the interface language', error)
    }
  }

  async function logout(): Promise<void> {
    try {
      await api.request<void>('/auth/logout', { method: 'POST', authRedirect: false })
    } catch (error) {
      // Signing out must also work offline; the server-side tokens then simply expire.
      console.warn('[auth] server-side logout failed, signing out locally', error)
    }
    tokenStore.clear()
    user.value = null
    await nuxtApp.runWithContext(() => navigateTo(nuxtApp.$localePath('/login')))
  }

  return {
    user: readonly(user),
    status: readonly(status),
    isAuthenticated,
    signIn,
    demoSignIn,
    logout,
    refreshUser,
    completeLogin,
    syncLocale,
  }
}
