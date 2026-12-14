import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { ApiError, createUser, patchUser, resetUserPassword } from '../../api/client'
import { ROLE_LABELS } from '../../auth/access'
import '../../auth/auth.css'
import type { AuthUser, Role, UserPatch } from '../../types/auth'
import { ROLES } from '../../types/auth'
import { buttonStyle } from '../reliability/reliabilityShared'

const ROLE_HELP: Record<Role, string> = {
  admin: 'Everything, including the Users page.',
  manager: 'The tools, and the Reliability page under Admin.',
  analyst: 'The tools only.',
}

function message(error: unknown): string {
  return error instanceof ApiError || error instanceof Error ? error.message : 'Something went wrong.'
}

interface Props {
  /** The person being edited, or null to add a new one. */
  person: AuthUser | null
  /** Whether the person being edited is the signed-in administrator (their own role and status are locked). */
  itsMe: boolean
  onClose: () => void
  /** Called after anything was saved, so the list can reload. */
  onChanged: () => void
}

/** Add a user, or edit one: name, user, role, Active/Inactive, and a password reset. */
export default function UserDialog({ person, itsMe, onClose, onChanged }: Props) {
  const adding = person === null
  const [name, setName] = useState(person?.name ?? '')
  const [username, setUsername] = useState(person?.username ?? '')
  const [role, setRole] = useState<Role>(person?.role ?? 'analyst')
  const [isActive, setIsActive] = useState(person?.is_active ?? true)
  const [newPassword, setNewPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [saved, setSaved] = useState<string | null>(null)
  const [secret, setSecret] = useState<string | null>(null)
  const [copied, setCopied] = useState(false)
  const [confirmReset, setConfirmReset] = useState(false)

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  const changes: UserPatch = {}
  if (person) {
    if (name.trim() !== person.name) changes.name = name.trim()
    if (username.trim().toLowerCase() !== person.username.toLowerCase()) changes.username = username.trim()
    if (role !== person.role) changes.role = role
    if (isActive !== person.is_active) changes.is_active = isActive
  }
  const dirty = Object.keys(changes).length > 0

  async function copy(text: string) {
    try {
      await navigator.clipboard.writeText(text)
      setCopied(true)
    } catch {
      setCopied(false)
    }
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    setError(null)
    setSaved(null)
    try {
      if (adding) {
        const result = await createUser({ name: name.trim(), username: username.trim(), role, password: newPassword || undefined })
        onChanged()
        if (result.temporary_password) {
          setSecret(result.temporary_password)
          setCopied(false)
        } else {
          onClose()
        }
      } else if (dirty && person) {
        await patchUser(person.id, changes)
        setSaved('Saved.')
        onChanged()
      }
    } catch (caught) {
      setError(message(caught))
    } finally {
      setBusy(false)
    }
  }

  async function resetPassword() {
    if (!person || busy) return
    if (!confirmReset) {
      setConfirmReset(true)
      return
    }
    setBusy(true)
    setError(null)
    setSaved(null)
    try {
      const result = await resetUserPassword(person.id, newPassword || undefined)
      setConfirmReset(false)
      setNewPassword('')
      onChanged()
      if (result.temporary_password) {
        setSecret(result.temporary_password)
        setCopied(false)
      } else {
        setSaved('The password was set. They must choose their own at next sign-in.')
      }
    } catch (caught) {
      setError(message(caught))
      setConfirmReset(false)
    } finally {
      setBusy(false)
    }
  }

  const title = person ? `Edit ${person.name}` : 'Add a user'

  return (
    <div
      className="auth-dialog-backdrop"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose()
      }}
    >
      <div className="auth-card users-dialog" role="dialog" aria-modal="true" aria-label={title}>
        <h2 className="auth-title">{title}</h2>
        {!adding && itsMe && <p className="auth-lead">This is your own account, so your role and status are locked. Ask another administrator to change them.</p>}
        {adding && <p className="auth-lead">They sign in with this user. Leave the password empty to have one generated; they must change it at first sign-in.</p>}

        {secret && (
          <div className="users-secret" role="status">
            <div style={{ flex: '1 1 220px' }}>
              {adding ? 'Account created. ' : ''}Temporary password for <strong>{name.trim() || person?.name}</strong>. It is shown <strong>only now</strong>:
              pass it on privately.
            </div>
            <code>{secret}</code>
            <button type="button" style={buttonStyle} onClick={() => void copy(secret)}>{copied ? 'Copied' : 'Copy'}</button>
            <button type="button" style={buttonStyle} onClick={onClose}>Done</button>
          </div>
        )}
        {error && <div className="auth-message auth-message--error" role="alert">{error}</div>}
        {saved && !error && <div className="auth-message auth-message--ok" role="status">{saved}</div>}

        {!secret && (
          <form onSubmit={submit}>
            <label className="auth-field">
              <span className="auth-field__label">Name</span>
              <input className="auth-input" value={name} onChange={(e) => setName(e.target.value)} required autoFocus />
            </label>
            <label className="auth-field">
              <span className="auth-field__label">User</span>
              <input
                className="auth-input"
                type="text"
                value={username}
                placeholder="Email or user name"
                autoCapitalize="none"
                autoCorrect="off"
                spellCheck={false}
                onChange={(e) => setUsername(e.target.value)}
                required
              />
              <div className="auth-hint">An email address, or a user name of 3 to 64 letters, numbers, dots, dashes or underscores.</div>
            </label>
            <label className="auth-field">
              <span className="auth-field__label">Role</span>
              <select
                className="auth-input"
                value={role}
                disabled={!adding && itsMe}
                onChange={(e) => setRole(e.target.value as Role)}
              >
                {ROLES.map((r) => (
                  <option key={r} value={r}>{ROLE_LABELS[r]}</option>
                ))}
              </select>
              <div className="auth-hint">{ROLE_HELP[role]}</div>
            </label>

            {!adding && (
              <div className="auth-field">
                <span className="auth-field__label">Status</span>
                <div className="users-segment" role="radiogroup" aria-label="Status">
                  <button
                    type="button"
                    role="radio"
                    aria-checked={isActive}
                    className={isActive ? 'is-on' : ''}
                    disabled={itsMe}
                    onClick={() => setIsActive(true)}
                  >
                    Active
                  </button>
                  <button
                    type="button"
                    role="radio"
                    aria-checked={!isActive}
                    className={!isActive ? 'is-on' : ''}
                    disabled={itsMe}
                    onClick={() => setIsActive(false)}
                  >
                    Inactive
                  </button>
                </div>
                <div className="auth-hint">An inactive account cannot sign in. Their history stays, and they are signed out at once.</div>
              </div>
            )}

            {adding && (
              <label className="auth-field">
                <span className="auth-field__label">Password (optional)</span>
                <input className="auth-input" type="text" autoComplete="off" value={newPassword} onChange={(e) => setNewPassword(e.target.value)} placeholder="Generate one" />
              </label>
            )}

            <div className="users-dialog__actions">
              <button type="button" style={buttonStyle} onClick={onClose}>{adding ? 'Cancel' : 'Close'}</button>
              <button
                type="submit"
                className="auth-submit"
                style={{ width: 'auto', padding: '0 18px' }}
                disabled={busy || !name.trim() || !username.trim() || (!adding && !dirty)}
              >
                {busy ? 'Saving…' : adding ? 'Add user' : 'Save changes'}
              </button>
            </div>
          </form>
        )}

        {!adding && !secret && (
          <div className="users-dialog__password">
            <div className="auth-field__label">Reset password</div>
            <p className="auth-hint" style={{ marginTop: 0 }}>
              Type a password, or leave it empty to generate one. They are signed out everywhere and must choose their own at next sign-in.
            </p>
            <div className="users-dialog__row">
              <input
                className="auth-input"
                type="text"
                autoComplete="off"
                value={newPassword}
                onChange={(e) => {
                  setNewPassword(e.target.value)
                  setConfirmReset(false)
                }}
                placeholder="Generate one"
                aria-label="New password"
              />
              <button type="button" style={buttonStyle} disabled={busy} onClick={() => void resetPassword()}>
                {confirmReset ? 'Confirm reset' : 'Reset password'}
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
