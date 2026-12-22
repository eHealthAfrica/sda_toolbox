import { useEffect, useRef, useState } from 'react'
import { ROLE_LABELS } from '../../auth/access'
import { useAuth } from '../../auth/AuthContext'
import ChangePasswordForm from '../../auth/ChangePasswordForm'
import '../../auth/auth.css'

function initials(name: string | null | undefined): string {
  const parts = (name ?? '').trim().split(/\s+/).filter(Boolean)
  if (parts.length === 0) return '?'
  const first = parts[0][0]
  const last = parts.length > 1 ? parts[parts.length - 1][0] : ''
  return (first + last).toUpperCase()
}

/** The person's avatar in the top bar: who they are, change password, sign out. */
export default function UserMenu() {
  const { user, signOut, replaceUser } = useAuth()
  const [open, setOpen] = useState(false)
  const [changing, setChanging] = useState(false)
  const [saved, setSaved] = useState(false)
  const rootRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    function onPointerDown(event: MouseEvent) {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) setOpen(false)
    }
    function onKey(event: KeyboardEvent) {
      if (event.key === 'Escape') setOpen(false)
    }
    document.addEventListener('mousedown', onPointerDown)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onPointerDown)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])

  useEffect(() => {
    if (!changing) return
    function onKey(event: KeyboardEvent) {
      if (event.key === 'Escape') setChanging(false)
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [changing])

  if (!user) return null
  const shownName = user.name || user.username

  return (
    <div className="user-menu" ref={rootRef}>
      <button
        type="button"
        className="user-menu__button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        aria-haspopup="menu"
        aria-label={`Account menu for ${shownName}`}
        title={shownName}
      >
        <span className="user-menu__avatar" aria-hidden="true">{initials(shownName)}</span>
        <span className="user-menu__name">{shownName}</span>
      </button>

      {open && (
        <div className="user-menu__panel" role="menu">
          <div className="user-menu__who">
            <div className="user-menu__who-name">{shownName}</div>
            <div className="user-menu__who-email">{user.username}</div>
            <span className="user-menu__role">{ROLE_LABELS[user.role] ?? user.role}</span>
          </div>
          <button
            type="button"
            role="menuitem"
            className="user-menu__item"
            onClick={() => {
              setOpen(false)
              setSaved(false)
              setChanging(true)
            }}
          >
            Change password
          </button>
          <button type="button" role="menuitem" className="user-menu__item" onClick={() => void signOut()}>
            Sign out
          </button>
        </div>
      )}

      {changing && (
        <div
          className="auth-dialog-backdrop"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) setChanging(false)
          }}
        >
          <div className="auth-card" role="dialog" aria-modal="true" aria-label="Change password">
            <h2 className="auth-title">Change password</h2>
            <p className="auth-lead">Your other signed-in browsers and devices will be signed out. This one stays signed in.</p>
            {saved ? (
              <>
                <div className="auth-message auth-message--ok" role="status">Your password was changed.</div>
                <button type="button" className="auth-submit" onClick={() => setChanging(false)}>Done</button>
              </>
            ) : (
              <ChangePasswordForm
                onChanged={(updated) => {
                  replaceUser(updated)
                  setSaved(true)
                }}
                onCancel={() => setChanging(false)}
              />
            )}
          </div>
        </div>
      )}
    </div>
  )
}
