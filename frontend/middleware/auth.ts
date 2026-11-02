import { tokenStore } from '~/utils/tokens'

// Tokens live in localStorage, so only the browser can tell a guest from a signed-in user. A stale
// token pair is caught later: the first API call fails to refresh and useApi opens the login page.
export default defineNuxtRouteMiddleware(() => {
  if (import.meta.server) return
  if (tokenStore.readAccess() !== null || tokenStore.readRefresh() !== null) return
  return navigateTo(useNuxtApp().$localePath('/login'))
})
