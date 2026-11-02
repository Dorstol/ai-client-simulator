export interface TokenPair {
  access_token: string
  refresh_token: string
  token_type: string
}

export interface TokenStore {
  readAccess(): string | null
  readRefresh(): string | null
  write(pair: TokenPair): void
  clear(): void
}

const ACCESS_KEY = 'access_token'
const REFRESH_KEY = 'refresh_token'

// Storage access can throw (privacy modes, blocked site data); a failure reads as "signed out".
export function createTokenStore(getStorage: () => Storage | null): TokenStore {
  function withStorage<T>(fallback: T, use: (storage: Storage) => T): T {
    try {
      const storage = getStorage()
      return storage ? use(storage) : fallback
    } catch {
      return fallback
    }
  }

  return {
    readAccess: () => withStorage(null, (storage) => storage.getItem(ACCESS_KEY)),
    readRefresh: () => withStorage(null, (storage) => storage.getItem(REFRESH_KEY)),
    write: (pair) =>
      withStorage(undefined, (storage) => {
        storage.setItem(ACCESS_KEY, pair.access_token)
        storage.setItem(REFRESH_KEY, pair.refresh_token)
      }),
    clear: () =>
      withStorage(undefined, (storage) => {
        storage.removeItem(ACCESS_KEY)
        storage.removeItem(REFRESH_KEY)
      }),
  }
}

export function browserStorage(): Storage | null {
  return import.meta.client ? window.localStorage : null
}

export const tokenStore: TokenStore = createTokenStore(browserStorage)

export function isTokenPair(value: unknown): value is TokenPair {
  if (typeof value !== 'object' || value === null) return false
  const pair = value as Record<string, unknown>
  return typeof pair.access_token === 'string' && typeof pair.refresh_token === 'string'
}
