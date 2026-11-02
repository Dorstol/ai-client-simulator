const RUSSIAN_FORMS = new Intl.PluralRules('ru')

/**
 * vue-i18n plural rule for Russian messages written as "one | few | many"
 * (1 отклик | 2 отклика | 5 откликов). vue-i18n's default rule only knows one/other.
 */
export function russianPlural(choice: number, choicesLength: number): number {
  if (choicesLength < 2) return 0
  if (choicesLength === 2) return Math.abs(choice) === 1 ? 0 : 1
  const category = RUSSIAN_FORMS.select(Math.abs(choice))
  if (category === 'one') return 0
  if (category === 'few') return 1
  return 2
}
