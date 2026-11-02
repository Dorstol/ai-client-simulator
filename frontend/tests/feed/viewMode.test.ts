import { describe, expect, it } from 'vitest'
import { FEED_VIEW_KEY, readFeedView, writeFeedView } from '~/utils/viewMode'

function memoryStorage(initial: Record<string, string> = {}): Storage {
  const data = new Map(Object.entries(initial))
  return {
    get length() {
      return data.size
    },
    clear: () => data.clear(),
    getItem: (key) => data.get(key) ?? null,
    key: (index) => [...data.keys()][index] ?? null,
    removeItem: (key) => void data.delete(key),
    setItem: (key, value) => void data.set(key, String(value)),
  }
}

function throwingStorage(): Storage {
  const fail = (): never => {
    throw new DOMException('blocked', 'SecurityError')
  }
  return { ...memoryStorage(), getItem: fail, setItem: fail, removeItem: fail }
}

describe('feed view persistence', () => {
  it('defaults to the list view when nothing is stored', () => {
    expect(readFeedView(() => memoryStorage())).toBe('list')
  })

  it('reads back the stored cards view', () => {
    expect(readFeedView(() => memoryStorage({ [FEED_VIEW_KEY]: 'cards' }))).toBe('cards')
  })

  it('falls back to the list view for an unknown stored value', () => {
    expect(readFeedView(() => memoryStorage({ [FEED_VIEW_KEY]: 'grid' }))).toBe('list')
  })

  it('stores the chosen view', () => {
    const storage = memoryStorage()

    writeFeedView(() => storage, 'cards')

    expect(storage.getItem(FEED_VIEW_KEY)).toBe('cards')
    expect(readFeedView(() => storage)).toBe('cards')
  })

  it('reads the list view when there is no storage (server render)', () => {
    expect(readFeedView(() => null)).toBe('list')
    expect(() => writeFeedView(() => null, 'cards')).not.toThrow()
  })

  it('survives storage that throws on every access', () => {
    expect(readFeedView(throwingStorage)).toBe('list')
    expect(() => writeFeedView(throwingStorage, 'cards')).not.toThrow()
  })

  it('survives a storage getter that throws (blocked site data)', () => {
    const blocked = (): Storage => {
      throw new DOMException('denied', 'SecurityError')
    }

    expect(readFeedView(blocked)).toBe('list')
    expect(() => writeFeedView(blocked, 'cards')).not.toThrow()
  })
})
