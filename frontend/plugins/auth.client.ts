import { useAuthStore } from '~/stores/auth'

export default defineNuxtPlugin({
  name: 'auth-session',
  setup() {
    // Not awaited: the page renders while the session loads; components read `status`.
    useAuthStore()
      .refreshUser()
      .catch((error: unknown) => {
        console.warn('[auth] could not load the signed-in user', error)
      })
  },
})
