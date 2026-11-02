import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

export interface Messages {
  [key: string]: string | Messages
}

// The nuxt test environment rewrites import.meta.url, so resolve from the project root.
export function readLocale(code: string): Messages {
  const file = resolve(process.cwd(), 'i18n/locales', `${code}.json`)
  return JSON.parse(readFileSync(file, 'utf8')) as Messages
}

/**
 * Replaces every message with `⟦key.path {param}…⟧`, keeping its placeholders. Rendered with
 * these messages, a component whose text all comes from `$t` shows nothing but markers and data.
 */
export function markerMessages(messages: Messages, prefix = ''): Messages {
  return Object.fromEntries(
    Object.entries(messages).map(([key, value]) => {
      const path = prefix ? `${prefix}.${key}` : key
      if (typeof value !== 'string') return [key, markerMessages(value, path)]
      const params = [...new Set([...value.matchAll(/\{(\w+)\}/g)].map((match) => match[1]))]
      return [key, `⟦${path}${params.map((param) => ` {${param}}`).join('')}⟧`]
    }),
  )
}

/** What is left of `text` after removing (possibly nested) markers and the given data values. */
export function leftoverText(text: string, dataValues: readonly string[]): string {
  let rest = text
  for (let previous = ''; previous !== rest; ) {
    previous = rest
    rest = rest.replace(/⟦[^⟦⟧]*⟧/g, ' ')
  }
  for (const value of [...dataValues].sort((a, b) => b.length - a.length)) {
    rest = rest.split(value).join(' ')
  }
  return rest.replace(/\s+/g, ' ').trim()
}

const TEXT_ATTRIBUTES = ['aria-label', 'title', 'placeholder', 'alt', 'aria-valuetext'] as const

/** Every human-readable attribute value under `root` that is not made of markers and data. */
export function hardcodedAttributes(root: Element, dataValues: readonly string[]): string[] {
  const found: string[] = []
  for (const element of [root, ...root.querySelectorAll('*')]) {
    for (const name of TEXT_ATTRIBUTES) {
      const value = element.getAttribute(name)
      if (value && leftoverText(value, dataValues) !== '') found.push(`${name}="${value}"`)
    }
  }
  return found
}
