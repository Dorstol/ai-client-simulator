import { russianPlural } from '#shared/plural'

export default defineI18nConfig(() => ({
  pluralRules: {
    ru: russianPlural,
  },
}))
