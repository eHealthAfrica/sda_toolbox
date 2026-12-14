// The signed-in browser's session token, kept apart from the API client so anything can read it without
// importing the (large) client. The token is an opaque random string the server looks up; it is not the
// password and carries no data. It lives in localStorage so a reload or a second tab stays signed in; each
// origin has its own storage, so the sandbox (a different port) never shares a session with the live app.
//
// Wrapped in try/catch because some locked-down browser profiles throw on any storage access; the person is
// then simply asked to sign in again each time.

export const TOKEN_STORAGE_KEY = 'toolbox.session'

let memoryToken: string | null = null

export function getToken(): string | null {
  try {
    return localStorage.getItem(TOKEN_STORAGE_KEY) ?? memoryToken
  } catch {
    return memoryToken
  }
}

export function setToken(token: string | null): void {
  memoryToken = token
  try {
    if (token) localStorage.setItem(TOKEN_STORAGE_KEY, token)
    else localStorage.removeItem(TOKEN_STORAGE_KEY)
  } catch {
    // Best effort, see above.
  }
}

// Told when the server says the session is no longer valid (it expired, the account was switched off, the role
// changed). The sign-in gate listens and shows the login screen.
type Listener = () => void
const unauthorizedListeners = new Set<Listener>()

export function onUnauthorized(listener: Listener): () => void {
  unauthorizedListeners.add(listener)
  return () => {
    unauthorizedListeners.delete(listener)
  }
}

export function notifyUnauthorized(): void {
  unauthorizedListeners.forEach((listener) => listener())
}

// 'live' normally; 'sandbox' for the sandbox build (VITE_APP_ENV, set by docker-compose.sandbox.yml).
export const APP_ENV: string = import.meta.env.VITE_APP_ENV ?? 'live'
export const IS_SANDBOX = APP_ENV === 'sandbox'
