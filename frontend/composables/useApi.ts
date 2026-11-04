import type { NuxtApp } from '#app'
import { useCurrentUser } from '~/composables/useCurrentUser'
import { withTimeout } from '~/utils/abort'
import { createApiClient, type ApiClient, type ApiOptions, type Transport } from '~/utils/api'
import { tokenStore } from '~/utils/tokens'

const REQUEST_TIMEOUT_MS = 15_000

// One client per Nuxt app: it owns the shared in-flight refresh, and a module-level singleton
// would leak that state across SSR requests.
const clients = new WeakMap<NuxtApp, ApiClient>()

export function useApiClient(): ApiClient {
  const nuxtApp = useNuxtApp()
  let client = clients.get(nuxtApp)
  if (!client) {
    client = createNuxtApiClient(nuxtApp)
    clients.set(nuxtApp, client)
  }
  return client
}

/** Calls the backend under `runtimeConfig.public.apiBase` (`/api/v1`), e.g. `useApi('/auth/me')`. */
export function useApi<T>(path: string, opts?: ApiOptions): Promise<T> {
  return useApiClient().request<T>(path, opts)
}

function createNuxtApiClient(nuxtApp: NuxtApp): ApiClient {
  const { apiBase } = useRuntimeConfig().public
  const currentUser = useCurrentUser()

  const transport: Transport = async (path, { method, body, query, headers, signal }) => {
    const response = await $fetch.raw<unknown>(path, {
      baseURL: apiBase,
      method,
      body: body as Record<string, unknown> | undefined,
      query,
      headers,
      signal: withTimeout(signal, REQUEST_TIMEOUT_MS),
      retry: 0,
      timeout: REQUEST_TIMEOUT_MS,
      ignoreResponseError: true,
    })
    return { status: response.status, data: response._data }
  }

  return createApiClient({
    transport,
    tokens: tokenStore,
    onAuthFailure: async ({ redirect }) => {
      currentUser.value = null
      if (!redirect || import.meta.server) return
      const loginPath = nuxtApp.$localePath('/login')
      if (nuxtApp.$router.currentRoute.value.path === loginPath) return
      await nuxtApp.runWithContext(() => navigateTo(loginPath))
    },
  })
}
