import { LOCALE_COOKIE, negotiateLocale } from '#shared/locales'

// The backend redirects Google's code to `{FRONTEND_URL}/auth/google/callback`, which has no
// locale prefix; forward it, query untouched, to the localized page in the user's language.
export default defineEventHandler((event) => {
  const locale = negotiateLocale(
    getCookie(event, LOCALE_COOKIE),
    getRequestHeader(event, 'accept-language'),
  )
  const queryStart = event.path.indexOf('?')
  const search = queryStart === -1 ? '' : event.path.slice(queryStart)
  return sendRedirect(event, `/${locale}/auth/google/callback${search}`, 302)
})
