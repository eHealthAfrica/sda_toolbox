// Mirrors toolbox/auth (the /auth routes).
export type Role = 'admin' | 'manager' | 'analyst'

export const ROLES: readonly Role[] = ['admin', 'manager', 'analyst']

export interface AuthUser {
  id: string
  username: string
  name: string
  role: Role
  is_active: boolean
  // True after an administrator created the account or reset the password: the person must choose their own
  // before they can use anything else.
  must_change_password: boolean
  created_at: string
  last_login_at: string | null
}

export interface LoginResponse {
  token: string
  expires_at: string
  user: AuthUser
}

export interface UserWithTemporaryPassword {
  user: AuthUser
  // Shown once, to the administrator, when the password was generated rather than typed. Null otherwise.
  temporary_password: string | null
}

export interface NewUserInput {
  username: string
  name: string
  role: Role
  // Leave out to have a temporary password generated.
  password?: string
}

export interface UserPatch {
  username?: string
  name?: string
  role?: Role
  is_active?: boolean
}

export interface AuthEvent {
  at: string
  event: string
  username: string | null
  actor: string | null
  ip: string | null
  detail: string | null
}
