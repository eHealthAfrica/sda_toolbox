import { useState } from 'react'
import type { FormEvent } from 'react'
import { changePassword } from '../api/client'
import type { AuthUser } from '../types/auth'
import { useAuth } from './AuthContext'
import { MIN_PASSWORD_LENGTH, newPasswordProblems } from './passwordRules'

interface Props {
  // Called with the updated user once the server has accepted the new password.
  onChanged: (user: AuthUser) => void
  // Shown as a second button next to Save (Cancel in the dialog); omitted on the forced screen.
  onCancel?: () => void
}

export default function ChangePasswordForm({ onChanged, onCancel }: Props) {
  const { user } = useAuth()
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [confirmation, setConfirmation] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [touched, setTouched] = useState(false)

  const problems = newPasswordProblems(next, confirmation, current)
  const showProblems = touched && problems.length > 0

  async function submit(event: FormEvent) {
    event.preventDefault()
    setTouched(true)
    if (busy || problems.length > 0 || !current) return
    setBusy(true)
    setError(null)
    try {
      onChanged(await changePassword(current, next))
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'The password could not be changed.')
      setBusy(false)
    }
  }

  return (
    <form onSubmit={submit} noValidate>
      {/* Lets a password manager file the new password under the right account. */}
      <input type="text" name="username" autoComplete="username" value={user?.username ?? ''} readOnly hidden />
      {error && <div className="auth-message auth-message--error" role="alert">{error}</div>}
      {showProblems && (
        <div className="auth-message auth-message--error" role="alert">{problems.join(' ')}</div>
      )}

      <label className="auth-field">
        <span className="auth-field__label">Current password</span>
        <input
          className="auth-input"
          type="password"
          autoComplete="current-password"
          autoFocus
          value={current}
          onChange={(e) => setCurrent(e.target.value)}
        />
      </label>
      <label className="auth-field">
        <span className="auth-field__label">New password</span>
        <input
          className="auth-input"
          type="password"
          autoComplete="new-password"
          value={next}
          onChange={(e) => setNext(e.target.value)}
        />
        <div className="auth-hint">At least {MIN_PASSWORD_LENGTH} characters. A few unrelated words make a good one.</div>
      </label>
      <label className="auth-field">
        <span className="auth-field__label">Repeat the new password</span>
        <input
          className="auth-input"
          type="password"
          autoComplete="new-password"
          value={confirmation}
          onChange={(e) => setConfirmation(e.target.value)}
        />
      </label>

      <div style={{ display: 'flex', gap: 10 }}>
        <button type="submit" className="auth-submit" disabled={busy || !current || !next}>
          {busy ? 'Saving…' : 'Save password'}
        </button>
        {onCancel && (
          <button
            type="button"
            className="auth-submit"
            style={{ background: 'var(--color-surface-2)', color: 'var(--color-text)', border: '1px solid var(--color-border)' }}
            onClick={onCancel}
            disabled={busy}
          >
            Cancel
          </button>
        )}
      </div>
    </form>
  )
}
