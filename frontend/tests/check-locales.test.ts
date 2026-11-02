import { spawnSync } from 'node:child_process'
import { mkdtempSync, rmSync, unlinkSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'

const SCRIPT = fileURLToPath(new URL('../scripts/check-locales.mjs', import.meta.url))
const LOCALES = ['ru', 'en', 'es', 'pt'] as const

type Messages = { [key: string]: string | Messages }

const COMPLETE: Messages = {
  app: { name: 'Freelance Simulator' },
  login: { cta: 'Sign in with Google', error: { network: 'Check your connection' } },
}

let dir: string

function writeLocale(code: string, messages: Messages | string): void {
  const text = typeof messages === 'string' ? messages : JSON.stringify(messages)
  writeFileSync(join(dir, `${code}.json`), text)
}

function writeAll(messages: Messages): void {
  for (const code of LOCALES) writeLocale(code, messages)
}

function check(...args: string[]): { status: number | null; output: string } {
  const result = spawnSync(process.execPath, [SCRIPT, ...args], { encoding: 'utf8' })
  return { status: result.status, output: `${result.stdout}${result.stderr}` }
}

beforeEach(() => {
  dir = mkdtempSync(join(tmpdir(), 'check-locales-'))
})

afterEach(() => {
  rmSync(dir, { recursive: true, force: true })
})

describe('check-locales', () => {
  it('exits zero when all four locale files share one key tree', () => {
    writeAll(COMPLETE)

    const { status } = check(dir)

    expect(status).toBe(0)
  })

  it('exits non-zero when pt.json lacks a key present in en.json', () => {
    writeAll(COMPLETE)
    writeLocale('pt', { app: { name: 'Simulador' }, login: { error: { network: 'Sem rede' } } })

    const { status, output } = check(dir)

    expect(status).not.toBe(0)
    expect(output).toContain('pt.json')
    expect(output).toContain('login.cta')
  })

  it.each([
    {
      name: 'a locale has a key the others lack',
      code: 'ru',
      messages: { ...COMPLETE, extra: { hint: 'Подсказка' } },
      expected: 'extra.hint',
    },
    {
      name: 'a key is a section in one file and a message in another',
      code: 'es',
      messages: { ...COMPLETE, login: 'Entrar' },
      expected: 'login',
    },
    {
      name: 'a message is empty',
      code: 'pt',
      messages: { ...COMPLETE, app: { name: '  ' } },
      expected: 'app.name',
    },
    {
      name: 'a file is not valid JSON',
      code: 'en',
      messages: '{ "app": ',
      expected: 'en.json',
    },
  ])('exits non-zero when $name', ({ code, messages, expected }) => {
    writeAll(COMPLETE)
    writeLocale(code, messages)

    const { status, output } = check(dir)

    expect(status).not.toBe(0)
    expect(output).toContain(`${code}.json`)
    expect(output).toContain(expected)
  })

  it('exits non-zero when a required locale file is missing', () => {
    writeAll(COMPLETE)
    unlinkSync(join(dir, 'es.json'))

    const { status, output } = check(dir)

    expect(status).not.toBe(0)
    expect(output).toContain('es.json')
  })

  it('checks the shipped locale files when no directory is given', () => {
    const { status } = check()

    expect(status).toBe(0)
  })
})
