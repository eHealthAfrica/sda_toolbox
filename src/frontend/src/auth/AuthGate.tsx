import type { ReactNode } from 'react'
import { useAuth } from './AuthContext'
import ErrorBoundary from './ErrorBoundary'
import ForcedPasswordChange from './ForcedPasswordChange'
import IdleGuard from './IdleGuard'
import LoginPage from './LoginPage'
import './auth.css'

/**
 * Everything inside is shown only to a signed-in person. Leaving it (signing out, a session that ended) unmounts
 * the app, which also drops whatever files and results were held in the pages' memory, so nothing is left on
 * screen for the next person at a shared computer.
 */
export default function AuthGate({ children }: { children: ReactNode }) {
  const { status, user } = useAuth()
  if (status === 'loading') return <div className="auth-loading" role="status">Checking your session…</div>
  if (status === 'signedOut' || !user) return <LoginPage />
  if (user.must_change_password) {
    return (
      <>
        <ForcedPasswordChange />
        <IdleGuard />
      </>
    )
  }
  return (
    <>
      <ErrorBoundary>{children}</ErrorBoundary>
      <IdleGuard />
    </>
  )
}
