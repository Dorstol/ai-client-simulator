#!/usr/bin/env node
// Fails (exit 1) unless every required locale file exists, parses, and has exactly the same
// key tree as the others with no blank messages. Usage: check-locales.mjs [locales-dir]
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

const REQUIRED_LOCALES = ['ru', 'en', 'es', 'pt']
const DEFAULT_DIR = fileURLToPath(new URL('../i18n/locales/', import.meta.url))

function isSection(value) {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function collect(value, prefix, entries) {
  for (const [key, child] of Object.entries(value)) {
    const path = prefix ? `${prefix}.${key}` : key
    if (isSection(child)) {
      entries.set(path, 'section')
      collect(child, path, entries)
    } else {
      entries.set(path, typeof child === 'string' && child.trim() === '' ? 'blank' : 'message')
    }
  }
  return entries
}

function load(dir, code) {
  const file = `${code}.json`
  let text
  try {
    text = readFileSync(join(dir, file), 'utf8')
  } catch {
    return { file, problem: 'file is missing' }
  }
  try {
    const parsed = JSON.parse(text)
    if (!isSection(parsed)) return { file, problem: 'top level must be an object' }
    return { file, entries: collect(parsed, '', new Map()) }
  } catch (error) {
    return { file, problem: `invalid JSON (${error.message})` }
  }
}

function check(dir) {
  const locales = REQUIRED_LOCALES.map((code) => load(dir, code))
  const problems = locales.filter((locale) => locale.problem).map((l) => `${l.file}: ${l.problem}`)
  const loaded = locales.filter((locale) => locale.entries)

  const allPaths = new Set(loaded.flatMap((locale) => [...locale.entries.keys()]))
  for (const path of [...allPaths].sort()) {
    const filesWith = (predicate) =>
      loaded.filter((locale) => predicate(locale.entries.get(path))).map((l) => l.file)
    const missing = filesWith((kind) => kind === undefined)
    const present = filesWith((kind) => kind !== undefined)
    if (missing.length > 0) {
      problems.push(`"${path}" is missing in ${missing.join(', ')} (present in ${present.join(', ')})`)
    }
    const blank = filesWith((kind) => kind === 'blank')
    if (blank.length > 0) problems.push(`"${path}" is blank in ${blank.join(', ')}`)
    const sections = filesWith((kind) => kind === 'section')
    const messages = filesWith((kind) => kind === 'message' || kind === 'blank')
    if (sections.length > 0 && messages.length > 0) {
      problems.push(
        `"${path}" is a section in ${sections.join(', ')} but a message in ${messages.join(', ')}`,
      )
    }
  }
  return problems
}

const dir = process.argv[2] ?? DEFAULT_DIR
const problems = check(dir)
if (problems.length > 0) {
  console.error(`Locale files in ${dir} are not key-identical:`)
  for (const problem of problems) console.error(`  - ${problem}`)
  process.exit(1)
}
console.log(`Locale files ${REQUIRED_LOCALES.join(', ')} are key-identical (${dir}).`)
