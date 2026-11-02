/** Mirrors the backend `UserResponse` (`GET /api/v1/auth/me`). */
export interface AuthUser {
  id: string
  email: string
  name: string
  picture: string | null
  locale: string
}

export function useCurrentUser() {
  return useState<AuthUser | null>('auth:user', () => null)
}
