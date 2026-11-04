import { useAuthStore } from '~/stores/auth'

export default defineNuxtPlugin({
  name: 'auth-session',
  setup(nuxtApp) {
    const auth = useAuthStore()
    // Not awaited: the page renders while the session loads; components read `status`.
    auth.refreshUser().catch((error: unknown) => {
      console.warn('[auth] could not load the signed-in user', error)
    })
    nuxtApp.hook('i18n:localeSwitched', ({ newLocale }) => {
      void auth.syncLocale(newLocale)
    })
  },
})
