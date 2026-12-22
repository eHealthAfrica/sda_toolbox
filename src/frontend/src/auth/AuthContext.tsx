import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'
import type { ReactNode } from 'react'
import { ApiError, fetchMe, login, logoutRequest } from '../api/client'
import { activityIsStale, IDLE_LIMIT_MS, idleNotice, markActivity } from '../api/activity'
import { getToken, onUnauthorized, setToken, TOKEN_STORAGE_KEY } from '../api/session'
import type { AuthUser } from '../types/auth'

type AuthStatus = 'loading' | 'signedOut' | 'signedIn'

interface AuthValue {
  status: AuthStatus
  user: AuthUser | null
  // A line for the sign-in screen: why the person is looking at it ("Your session ended…").
  notice: string | null
  signIn: (username: string, password: string) => Promise<void>
  signOut: () => Promise<void>
  // Signs out because of inactivity, and tells the person why on the sign-in screen. Only IdleGuard calls it.
  signOutIdle: () => Promise<void>
  // After the person changes their own password or the server reports a changed user.
  replaceUser: (user: AuthUser) => void
}

const AuthContext = createContext<AuthValue | null>(null)

/**
 * Who is signed in. On start it asks the server whether the stored session token is still good (GET
 * /auth/me); it then follows the server: a 401 from any later call (the session expired, the account was
 * switched off, the role changed) puts the person back on the sign-in screen, and signing out in another tab
 * does the same here.
 */
export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<AuthStatus>(() => (getToken() ? 'loading' : 'signedOut'))
  const [user, setUser] = useState<AuthUser | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const endSession = useCallback((message: string | null) => {
    setToken(null)
    setUser(null)
    setNotice(message)
    setStatus('signedOut')
  }, [])

  useEffect(() => {
    if (!getToken()) return
    // A session left behind for longer than the idle limit (a tab or browser closed overnight, a computer that
    // slept) is not picked up again. The server session is ended too, so the token is dead everywhere.
    if (activityIsStale(IDLE_LIMIT_MS)) {
      void logoutRequest().catch(() => undefined)
      endSession(idleNotice())
      return
    }
    let cancelled = false
    fetchMe()
      .then((me) => {
        if (cancelled) return
        setUser(me)
        setStatus('signedIn')
      })
      .catch((error: unknown) => {
        if (cancelled) return
        if (error instanceof ApiError && error.status === 401) {
          endSession('Your session ended. Sign in again to continue.')
        } else {
          // The server could not be reached. Keep the token (the session may well still be good) and ask the
          // person to sign in, with the reason, rather than loading forever.
          setUser(null)
          setNotice('The server could not be reached. Check your connection, then sign in.')
          setStatus('signedOut')
        }
      })
    return () => {
      cancelled = true
    }
  }, [endSession])

  useEffect(() => onUnauthorized(() => endSession('Your session ended. Sign in again to continue.')), [endSession])

  useEffect(() => {
    function onStorage(event: StorageEvent) {
      if (event.key === TOKEN_STORAGE_KEY && !event.newValue) endSession(null)
    }
    window.addEventListener('storage', onStorage)
    return () => window.removeEventListener('storage', onStorage)
  }, [endSession])

  const signIn = useCallback(async (username: string, password: string) => {
    const result = await login(username, password)
    setToken(result.token)
    markActivity(Date.now(), true)
    setUser(result.user)
    setNotice(null)
    setStatus('signedIn')
  }, [])

  const signOut = useCallback(async () => {
    try {
      await logoutRequest()
    } catch {
      // The session is dropped here either way; at worst it lingers on the server until it expires.
    }
    endSession(null)
  }, [endSession])

  const signOutIdle = useCallback(async () => {
    try {
      await logoutRequest()
    } catch {
      // Dropped here either way, as in signOut.
    }
    endSession(idleNotice())
  }, [endSession])

  const value = useMemo<AuthValue>(
    () => ({ status, user, notice, signIn, signOut, signOutIdle, replaceUser: setUser }),
    [status, user, notice, signIn, signOut, signOutIdle],
  )
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth(): AuthValue {
  const value = useContext(AuthContext)
  if (!value) throw new Error('useAuth must be used inside <AuthProvider>.')
  return value
}
