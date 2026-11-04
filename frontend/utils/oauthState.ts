/** sessionStorage key of the OAuth `state` this tab sent to Google. */
export const OAUTH_STATE_KEY = 'oauth_state'

/** 32 random bytes as base64url (43 characters), as the backend's login route accepts. */
export function createOAuthState(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(32))
  return btoa(String.fromCharCode(...bytes))
    .replace(/\+/g, '-')
    .replace(/\//g, '_')
    .replace(/=+$/, '')
}

export function rememberOAuthState(state: string): void {
  try {
    sessionStorage.setItem(OAUTH_STATE_KEY, state)
  } catch (error) {
    // Without storage the callback cannot match the state and refuses the sign-in.
    console.warn('[auth] could not keep the sign-in state', error)
  }
}

/** Returns the stored state once and forgets it, so a link cannot be replayed in this tab. */
export function takeOAuthState(): string | null {
  try {
    const state = sessionStorage.getItem(OAUTH_STATE_KEY)
    sessionStorage.removeItem(OAUTH_STATE_KEY)
    return state
  } catch {
    return null
  }
}
