import { DEFAULT_LOCALE, LOCALE_COOKIE, LOCALES } from './shared/locales'

export default defineNuxtConfig({
  compatibilityDate: '2026-11-02',
  // `pages/`, `composables/`, `stores/` live at the project root instead of Nuxt 4's `app/`.
  srcDir: '.',
  modules: ['@nuxtjs/i18n'],
  devtools: { enabled: false },
  css: ['~/assets/css/tokens.css', '~/assets/css/base.css'],

  app: {
    head: {
      link: [
        { rel: 'preconnect', href: 'https://fonts.googleapis.com' },
        { rel: 'preconnect', href: 'https://fonts.gstatic.com', crossorigin: '' },
        {
          rel: 'stylesheet',
          href: 'https://fonts.googleapis.com/css2?family=Fira+Sans+Extra+Condensed:wght@500;600;700&family=Golos+Text:wght@400..700&display=swap',
        },
      ],
      meta: [
        { name: 'theme-color', content: '#EEF1F8', media: '(prefers-color-scheme: light)' },
        { name: 'theme-color', content: '#0C1130', media: '(prefers-color-scheme: dark)' },
      ],
    },
  },

  runtimeConfig: {
    // Server-only; read by server/routes/api/v1/[...path].ts. Override with NUXT_BACKEND_URL.
    backendUrl: 'http://localhost:8000',
    public: {
      apiBase: '/api/v1',
      // Shows "Try the demo" on the login page; the backend serves it only with ENV=dev.
      // Override with NUXT_PUBLIC_DEMO_LOGIN=true.
      demoLogin: false,
    },
  },

  i18n: {
    strategy: 'prefix',
    defaultLocale: DEFAULT_LOCALE,
    // Absolute hreflang/canonical links; override per deployment with NUXT_PUBLIC_I18N_BASE_URL.
    baseUrl: 'http://localhost:3000',
    locales: LOCALES.map((locale) => ({ ...locale, file: `${locale.code}.json` })),
    detectBrowserLanguage: {
      useCookie: true,
      cookieKey: LOCALE_COOKIE,
      redirectOn: 'root',
      fallbackLocale: DEFAULT_LOCALE,
    },
  },
})
