import { useState } from 'react'
import type { FormEvent } from 'react'
import { IS_SANDBOX } from '../api/session'
import { useAuth } from './AuthContext'
import './auth.css'

export function BrandHeader() {
  return (
    <div className="auth-brand">
      <div className="auth-brand__mark" aria-hidden="true">
        {/* Same toolbox-with-a-settlement-point icon as the sidebar and the browser tab. */}
        <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#fff" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
          <rect x="3" y="9.5" width="18" height="11" rx="2.5" />
          <path d="M9 9.5V7.2a1.7 1.7 0 0 1 1.7-1.7h2.6A1.7 1.7 0 0 1 15 7.2v2.3" />
          <path d="M3 14.5h18" />
          <circle cx="12" cy="14.5" r="1.6" fill="#fff" stroke="none" />
        </svg>
      </div>
      <div>
        <div className="auth-brand__name">SDA Toolbox</div>
        <div className="auth-brand__sub">Settlement data workspace</div>
      </div>
    </div>
  )
}

export function PoweredBy() {
  return (
    <div className="auth-powered">
      <span>Powered by</span>
      <img src="/eha-logo.png" alt="eHealth Africa" />
    </div>
  )
}

/** The sign-in screen. Shown whenever nobody is signed in. */
export default function LoginPage() {
  const { signIn, notice } = useAuth()
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    setError(null)
    try {
      await signIn(username.trim(), password)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Sign-in failed.')
      setPassword('')
      setBusy(false)
    }
  }

  return (
    <div className="auth-screen">
      <form className="auth-card" onSubmit={submit} noValidate>
        {IS_SANDBOX && <div className="auth-ribbon">Sandbox</div>}
        <BrandHeader />
        <h1 className="auth-title">Sign in</h1>
        <p className="auth-lead">
          {IS_SANDBOX
            ? 'This is the sandbox: a copy of the Toolbox for testing. Use your usual Toolbox user and password.'
            : 'Use the user and password your administrator gave you.'}
        </p>

        {notice && !error && <div className="auth-message auth-message--info" role="status">{notice}</div>}
        {error && <div className="auth-message auth-message--error" role="alert">{error}</div>}

        <label className="auth-field">
          <span className="auth-field__label">User</span>
          <input
            className="auth-input"
            type="text"
            name="username"
            autoComplete="username"
            autoCapitalize="none"
            autoCorrect="off"
            spellCheck={false}
            placeholder="Email or user name"
            autoFocus
            required
            value={username}
            onChange={(e) => setUsername(e.target.value)}
          />
        </label>

        <label className="auth-field">
          <span className="auth-field__label">Password</span>
          <div className="auth-input-row">
            <input
              className="auth-input auth-input--with-button"
              type={showPassword ? 'text' : 'password'}
              name="password"
              autoComplete="current-password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
            <button
              type="button"
              className="auth-input-row__button"
              onClick={() => setShowPassword((shown) => !shown)}
              aria-pressed={showPassword}
            >
              {showPassword ? 'Hide' : 'Show'}
            </button>
          </div>
        </label>

        <button type="submit" className="auth-submit" disabled={busy || !username.trim() || !password}>
          {busy ? 'Signing in…' : 'Sign in'}
        </button>
        <div className="auth-hint">Forgot your password? Ask an administrator to reset it.</div>
      </form>
      <PoweredBy />
    </div>
  )
}
