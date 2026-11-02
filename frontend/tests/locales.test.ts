import { describe, expect, it } from 'vitest'
import { DEFAULT_LOCALE, LOCALES, negotiateLocale } from '~~/shared/locales'

describe('negotiateLocale', () => {
  it.each([
    { name: 'the remembered cookie', cookie: 'es', accept: 'pt-BR,pt;q=0.9', expected: 'es' },
    { name: 'Accept-Language when the cookie is unknown', cookie: 'xx', accept: 'ru', expected: 'ru' },
    { name: 'the primary subtag of a regional tag', cookie: undefined, accept: 'pt-BR', expected: 'pt' },
    {
      name: 'the highest quality supported language',
      cookie: undefined,
      accept: 'de;q=1, es;q=0.4, ru;q=0.8',
      expected: 'ru',
    },
    { name: 'the default when nothing matches', cookie: undefined, accept: 'de, fr', expected: 'en' },
    { name: 'the default without any hint', cookie: undefined, accept: undefined, expected: 'en' },
    { name: 'the default for a malformed header', cookie: '', accept: ';;q=x,', expected: 'en' },
  ])('picks $name', ({ cookie, accept, expected }) => {
    expect(negotiateLocale(cookie, accept)).toBe(expected)
  })

  it('ships the four required locales with English as the default', () => {
    expect(LOCALES.map((locale) => locale.code)).toEqual(['ru', 'en', 'es', 'pt'])
    expect(DEFAULT_LOCALE).toBe('en')
  })
})
