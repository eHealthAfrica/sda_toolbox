import { useMemo, useState } from 'react'
import { fetchAuthEvents, fetchUsers } from '../../api/client'
import { ROLE_LABELS } from '../../auth/access'
import { useAuth } from '../../auth/AuthContext'
import '../../auth/auth.css'
import type { AuthUser } from '../../types/auth'
import { Card, EmptyNote, Pill, buttonStyle, primaryButtonStyle, tdStyle, thStyle } from '../reliability/reliabilityShared'
import UserDialog from './UserDialog'
import { useAdminData } from './useAdminData'

function when(value: string | null): string {
  if (!value) return 'Never'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })
}

type Dialog = { kind: 'add' } | { kind: 'edit'; person: AuthUser } | null

/** Admin → Users: who can sign in, with what role, when they last did, and whether the account is active.
 *  Administrators only. Add, edit and reset passwords from here. */
export default function UsersTab({ active }: { active: boolean }) {
  const { user: me } = useAuth()
  const users = useAdminData(fetchUsers, active, 0)
  const events = useAdminData(() => fetchAuthEvents(30), active, 0)

  const [dialog, setDialog] = useState<Dialog>(null)
  const [query, setQuery] = useState('')
  const [showEvents, setShowEvents] = useState(false)

  const list = users.data ?? []
  const shown = useMemo(() => {
    const needle = query.trim().toLowerCase()
    if (!needle) return list
    return list.filter((person) => person.name.toLowerCase().includes(needle) || person.username.toLowerCase().includes(needle))
  }, [list, query])
  const activeCount = list.filter((person) => person.is_active).length

  function refresh() {
    users.reload()
    events.reload()
  }

  return (
    <div style={{ display: 'grid', gap: 16 }}>
      <Card
        title="Users"
        sub={`${list.length} account${list.length === 1 ? '' : 's'}, ${activeCount} active. A role change or setting someone inactive signs them out at once.`}
        right={
          <button type="button" style={primaryButtonStyle} onClick={() => setDialog({ kind: 'add' })}>
            Add user
          </button>
        }
      >
        {list.length > 6 && (
          <input
            className="users-search"
            type="search"
            placeholder="Find a name or user"
            aria-label="Find a user"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            style={{ marginTop: 10 }}
          />
        )}
        {users.state === 'loading' && <EmptyNote>Loading…</EmptyNote>}
        {users.state === 'error' && <EmptyNote>The list could not be loaded.</EmptyNote>}
        {users.state === 'unavailable' && <EmptyNote>This backend has no user management yet.</EmptyNote>}
        {list.length > 0 && shown.length === 0 && <EmptyNote>No one matches that.</EmptyNote>}
        {shown.length > 0 && (
          <div style={{ overflowX: 'auto', marginTop: 8 }}>
            <table className="users-table">
              <thead>
                <tr>
                  <th style={thStyle}>User</th>
                  <th style={thStyle}>Role</th>
                  <th style={thStyle}>Last login</th>
                  <th style={thStyle}>Status</th>
                  <th style={thStyle} />
                </tr>
              </thead>
              <tbody>
                {shown.map((person) => {
                  const itsMe = person.id === me?.id
                  return (
                    <tr key={person.id} style={person.is_active ? undefined : { opacity: 0.65 }}>
                      <td style={tdStyle}>
                        <div className="users-person__name">
                          {person.name}
                          {itsMe && <span style={{ marginLeft: 6, fontSize: 11, fontWeight: 400, color: 'var(--color-text-muted)' }}>(you)</span>}
                        </div>
                        <div className="users-person__user">{person.username}</div>
                      </td>
                      <td style={tdStyle}>{ROLE_LABELS[person.role]}</td>
                      <td style={tdStyle}>{when(person.last_login_at)}</td>
                      <td style={tdStyle}>
                        {person.is_active ? (
                          <Pill label="Active" background="#e9f8e9" color="#0a7a0a" />
                        ) : (
                          <Pill label="Inactive" background="#eeede9" color="var(--color-text-secondary)" />
                        )}
                        {person.is_active && person.must_change_password && (
                          <div className="users-person__user" title="They have not chosen their own password yet">Password change pending</div>
                        )}
                      </td>
                      <td style={{ ...tdStyle, whiteSpace: 'nowrap', textAlign: 'right' }}>
                        <button type="button" style={buttonStyle} onClick={() => setDialog({ kind: 'edit', person })}>
                          Edit
                        </button>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <Card
        title="Sign-in activity"
        sub="Recent sign-ins, failed attempts and account changes. Passwords are never recorded."
        right={<button type="button" style={buttonStyle} onClick={() => setShowEvents((s) => !s)}>{showEvents ? 'Hide' : 'Show'}</button>}
      >
        {showEvents && (events.data ?? []).length === 0 && <EmptyNote>Nothing recorded yet.</EmptyNote>}
        {showEvents && (events.data ?? []).length > 0 && (
          <div style={{ overflowX: 'auto', marginTop: 8 }}>
            <table className="users-table">
              <thead>
                <tr>
                  <th style={thStyle}>When</th>
                  <th style={thStyle}>Event</th>
                  <th style={thStyle}>Account</th>
                  <th style={thStyle}>By</th>
                  <th style={thStyle}>Detail</th>
                </tr>
              </thead>
              <tbody>
                {(events.data ?? []).map((item, index) => (
                  <tr key={`${item.at}-${index}`}>
                    <td style={tdStyle}>{when(item.at)}</td>
                    <td style={tdStyle}>{item.event.replace(/_/g, ' ')}</td>
                    <td style={tdStyle}>{item.username ?? ''}</td>
                    <td style={tdStyle}>{item.actor ?? ''}</td>
                    <td style={tdStyle}>{item.detail ?? ''}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      {dialog && (
        <UserDialog
          // A new key per person so the form starts from that person's values each time.
          key={dialog.kind === 'edit' ? dialog.person.id : 'add'}
          person={dialog.kind === 'edit' ? (list.find((p) => p.id === dialog.person.id) ?? dialog.person) : null}
          itsMe={dialog.kind === 'edit' && dialog.person.id === me?.id}
          onClose={() => setDialog(null)}
          onChanged={refresh}
        />
      )}
    </div>
  )
}
