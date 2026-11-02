export const LOCALES = [
  { code: 'ru', language: 'ru-RU', name: 'Русский' },
  { code: 'en', language: 'en-US', name: 'English' },
  { code: 'es', language: 'es-ES', name: 'Español' },
  { code: 'pt', language: 'pt-BR', name: 'Português' },
] as const

export type LocaleCode = (typeof LOCALES)[number]['code']

export const DEFAULT_LOCALE: LocaleCode = 'en'

/** Cookie in which @nuxtjs/i18n remembers the chosen interface language. */
export const LOCALE_COOKIE = 'i18n_redirected'

export function isLocaleCode(value: unknown): value is LocaleCode {
  return LOCALES.some((locale) => locale.code === value)
}

function preferredLanguages(acceptLanguage: string): string[] {
  return acceptLanguage
    .split(',')
    .map((part, index) => {
      const [tag = '', ...params] = part.trim().split(';')
      const qParam = params.find((param) => param.trim().startsWith('q='))
      const quality = qParam ? Number(qParam.trim().slice(2)) : 1
      return { primary: tag.split('-')[0]?.toLowerCase() ?? '', quality, index }
    })
    .filter((entry) => entry.primary !== '' && Number.isFinite(entry.quality) && entry.quality > 0)
    .sort((a, b) => b.quality - a.quality || a.index - b.index)
    .map((entry) => entry.primary)
}

export function negotiateLocale(
  cookieLocale: string | undefined,
  acceptLanguage: string | undefined,
): LocaleCode {
  if (isLocaleCode(cookieLocale)) return cookieLocale
  const match = preferredLanguages(acceptLanguage ?? '').find(isLocaleCode)
  return match ?? DEFAULT_LOCALE
}
