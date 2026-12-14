import { useEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { useJobTracker, countJobEventsSince } from '../../state/jobTracker'
import type { JobRecord } from '../../state/jobTracker'
import { IS_SANDBOX } from '../../api/session'
import { useCanAccessAdmin } from '../../auth/access'
import { useUnresolvedIncidentCount } from '../../state/openIncidents'
import { useTickets } from '../tickets/TicketsContext'
import DataWarningBanner from './DataWarningBanner'
import SandboxStrip from './SandboxStrip'
import UserMenu from './UserMenu'
import { ADMIN_ITEM, DASHBOARD_ITEM, NAV_GROUPS, VIEW_NAV_LABELS } from './navConfig'
import type { AppView } from './navConfig'
import '../../App.css'

// Pages import AppView from here; the type itself now lives in navConfig.tsx next to the nav data.
export type { AppView } from './navConfig'

// Persists purely as a UI-chrome convenience — not app data, so plain
// localStorage (rather than anything server-side) is the right place for
// it; wrapped in try/catch since some locked-down browser profiles throw on
// any localStorage access at all, in which case collapse just resets to
// expanded on the next load instead of erroring the whole shell.
const SIDEBAR_COLLAPSED_KEY = 'toolbox.sidebarCollapsed'

function getInitialSidebarCollapsed(): boolean {
  try {
    return localStorage.getItem(SIDEBAR_COLLAPSED_KEY) === '1'
  } catch {
    return false
  }
}

const RECENT_ACTIVITY_LIMIT = 8

function formatRelativeTime(timestampMs: number): string {
  const deltaSeconds = Math.max(0, Math.round((Date.now() - timestampMs) / 1000))
  if (deltaSeconds < 5) return 'just now'
  if (deltaSeconds < 60) return `${deltaSeconds}s ago`
  const deltaMinutes = Math.round(deltaSeconds / 60)
  if (deltaMinutes < 60) return `${deltaMinutes}m ago`
  const deltaHours = Math.round(deltaMinutes / 60)
  return `${deltaHours}h ago`
}

interface AppShellProps {
  title: string
  subtitle?: string
  activeView: AppView
  onNavigate: (view: AppView) => void
  // The book icon in the top bar: opens the Documentation page, or goes back from it.
  onToggleDocs: () => void
  children: ReactNode
}

export default function AppShell({ title, subtitle, activeView, onNavigate, onToggleDocs, children }: AppShellProps) {
  const [collapsed, setCollapsed] = useState(getInitialSidebarCollapsed)
  const showAdmin = useCanAccessAdmin()
  const unresolvedIncidents = useUnresolvedIncidentCount(showAdmin)
  const { openReport, openMine, openCount, unread } = useTickets()

  useEffect(() => {
    try {
      localStorage.setItem(SIDEBAR_COLLAPSED_KEY, collapsed ? '1' : '0')
    } catch {
      // See getInitialSidebarCollapsed — best-effort only.
    }
  }, [collapsed])

  // Notification bell: badge count + dropdown, driven by state/jobTracker.tsx
  // — the same session-scoped store every page's handleSubmit already
  // reports into via startJob/completeJob/failJob, just never displayed
  // anywhere before now. `lastSeenAt` marks the last time the panel was
  // opened; countJobEventsSince derives "how many start/complete/fail events
  // have happened since then" straight from each job's own timestamps, so
  // the badge updates the instant any page's job transitions — no polling,
  // no separate event log to keep in sync.
  const { jobs } = useJobTracker()
  const [notifOpen, setNotifOpen] = useState(false)
  const [lastSeenAt, setLastSeenAt] = useState(0)
  const notifRef = useRef<HTMLDivElement>(null)

  const unreadCount = useMemo(() => countJobEventsSince(jobs, lastSeenAt), [jobs, lastSeenAt])

  const recentJobs = useMemo(() => {
    const withActivityAt = jobs.map((job) => ({ job, activityAt: job.endedAt ?? job.startedAt }))
    withActivityAt.sort((a, b) => b.activityAt - a.activityAt)
    return withActivityAt.slice(0, RECENT_ACTIVITY_LIMIT).map(({ job }) => job)
  }, [jobs])

  function toggleNotifPanel() {
    setNotifOpen((open) => {
      const next = !open
      if (next) setLastSeenAt(Date.now())
      return next
    })
  }

  useEffect(() => {
    if (!notifOpen) return
    function handlePointerDown(event: MouseEvent) {
      if (notifRef.current && !notifRef.current.contains(event.target as Node)) {
        setNotifOpen(false)
      }
    }
    document.addEventListener('mousedown', handlePointerDown)
    return () => document.removeEventListener('mousedown', handlePointerDown)
  }, [notifOpen])

  function jobRowLabel(job: JobRecord): string {
    return VIEW_NAV_LABELS[job.view] ?? job.view
  }

  return (
    <div className="app-shell">
      <aside className={`app-sidebar${collapsed ? ' app-sidebar--collapsed' : ''}`}>
        <div className="app-sidebar__brand">
          <div className="app-sidebar__brand-mark" aria-hidden="true">
            {/* Same toolbox-with-a-settlement-point icon as the browser tab (public/favicon.svg). */}
            <svg viewBox="0 0 24 24" fill="none" stroke="#fff" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
              <rect x="3" y="9.5" width="18" height="11" rx="2.5" />
              <path d="M9 9.5V7.2a1.7 1.7 0 0 1 1.7-1.7h2.6A1.7 1.7 0 0 1 15 7.2v2.3" />
              <path d="M3 14.5h18" />
              <circle cx="12" cy="14.5" r="1.6" fill="#fff" stroke="none" />
            </svg>
          </div>
          {!collapsed && (
            <div>
              <div className="app-sidebar__brand-name">SDA Toolbox</div>
              <div className="app-sidebar__brand-sub">{IS_SANDBOX ? 'Sandbox · for testing' : 'Settlement data workspace'}</div>
            </div>
          )}
        </div>
        <nav className="app-sidebar__nav">
          <div className="app-sidebar__group">
            <div
              className={`app-sidebar__item${activeView === DASHBOARD_ITEM.view ? ' app-sidebar__item--active' : ''}`}
              onClick={() => onNavigate(DASHBOARD_ITEM.view)}
              title={collapsed ? DASHBOARD_ITEM.label : undefined}
            >
              {DASHBOARD_ITEM.icon}
              {!collapsed && DASHBOARD_ITEM.label}
            </div>
          </div>
          {NAV_GROUPS.map((group) => (
            <div key={group.label} className="app-sidebar__group">
              {!collapsed && <div className="app-sidebar__group-label">{group.label}</div>}
              {group.items.map((item) => (
                <div
                  key={item.view}
                  className={`app-sidebar__item${activeView === item.view ? ' app-sidebar__item--active' : ''}`}
                  onClick={() => onNavigate(item.view)}
                  title={collapsed ? item.label : undefined}
                >
                  {item.icon}
                  {!collapsed && item.label}
                  {!collapsed && item.badge && <span className="app-sidebar__badge">{item.badge}</span>}
                </div>
              ))}
            </div>
          ))}
        </nav>
        {showAdmin && (
          <div className="app-sidebar__admin">
            <div
              className={`app-sidebar__item app-sidebar__item--admin${activeView === ADMIN_ITEM.view ? ' app-sidebar__item--active' : ''}`}
              onClick={() => onNavigate(ADMIN_ITEM.view)}
              title={collapsed ? ADMIN_ITEM.label : undefined}
              aria-label="Admin"
            >
              {ADMIN_ITEM.icon}
              {!collapsed && ADMIN_ITEM.label}
              {!collapsed && unresolvedIncidents > 0 && (
                <span className="app-sidebar__count" title={`${unresolvedIncidents} unresolved incident${unresolvedIncidents === 1 ? '' : 's'}`}>
                  {unresolvedIncidents}
                </span>
              )}
            </div>
          </div>
        )}
        <div className="app-sidebar__footer">
          {collapsed ? (
            <img src="/eha-mark.png" alt="eHealth Africa" className="app-sidebar__footer-mark" title="Powered by eHealth Africa" />
          ) : (
            <>
              <div className="app-sidebar__footer-label">Powered by</div>
              <img src="/eha-logo.png" alt="eHealth Africa" className="app-sidebar__footer-logo" />
            </>
          )}
        </div>
        <button
          type="button"
          className="app-sidebar__toggle"
          onClick={() => setCollapsed((c) => !c)}
          aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          aria-expanded={!collapsed}
          title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
        >
          <svg width="13" height="13" viewBox="0 0 16 16" fill="none" style={{ transform: collapsed ? 'rotate(180deg)' : undefined }}>
            <path d="M10 3L5 8l5 5" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        </button>
      </aside>
      <div className="app-main-col">
        {/* The two static sample-data pills that used to sit here ("Kebbi
            State" / "Round 2 · Day 4") were replaced with a single live
            control: a dropdown that jumps straight to any tool, built from
            the same NAV_GROUPS/DASHBOARD_ITEM data the sidebar itself
            renders from, so the two navigation surfaces can never drift out
            of sync. The notification bell is likewise now live rather than
            decorative — see the useJobTracker()-backed state above. The
            avatar is the signed-in person's initials, which opens the account
            menu (who they are, change password, sign out) — see UserMenu. */}
        <SandboxStrip />
        <div className="app-topbar">
          <div className="app-topbar__crumb">{title}</div>
          <div className="app-topbar__spacer" />
          <div className="app-topbar__tool-select">
            <svg width="14" height="14" viewBox="0 0 16 16" fill="none">
              <rect x="1.5" y="1.5" width="5" height="5" rx="1.1" stroke="currentColor" strokeWidth="1.3" />
              <rect x="9.5" y="1.5" width="5" height="5" rx="1.1" stroke="currentColor" strokeWidth="1.3" />
              <rect x="1.5" y="9.5" width="5" height="5" rx="1.1" stroke="currentColor" strokeWidth="1.3" />
              <rect x="9.5" y="9.5" width="5" height="5" rx="1.1" stroke="currentColor" strokeWidth="1.3" />
            </svg>
            <select
              value={activeView}
              onChange={(e) => onNavigate(e.target.value as AppView)}
              aria-label="Jump to tool"
            >
              {activeView === 'docs' && (
                <option value="docs" disabled>
                  Documentation
                </option>
              )}
              <option value={DASHBOARD_ITEM.view}>{DASHBOARD_ITEM.label}</option>
              {NAV_GROUPS.map((group) => (
                <optgroup key={group.label} label={group.label}>
                  {group.items.map((item) => (
                    <option key={item.view} value={item.view}>
                      {item.label}
                    </option>
                  ))}
                </optgroup>
              ))}
              {showAdmin && (
                <optgroup label="Administration">
                  <option value={ADMIN_ITEM.view}>{ADMIN_ITEM.label}</option>
                </optgroup>
              )}
            </select>
          </div>
          <button
            type="button"
            className="tk-topbtn"
            onClick={() => openMine()}
            title={unread > 0 ? `${unread} ticket${unread === 1 ? ' has' : 's have'} a new reply` : 'The tickets you have raised'}
            style={{ marginRight: 8 }}
          >
            <span className="tk-topbtn__label">My tickets</span>
            {openCount > 0 && <span className={`tk-topbtn__badge${unread > 0 ? ' tk-topbtn__badge--new' : ''}`}>{openCount}</span>}
          </button>
          <button
            type="button"
            className="tk-topbtn"
            onClick={() => openReport({ view: activeView, page: title })}
            title="Report a problem or ask for something"
            style={{ marginRight: 8 }}
          >
            <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">
              <path d="M2 4.2C2 3.5 2.6 3 3.2 3h9.6c.7 0 1.2.5 1.2 1.2v6.1c0 .7-.5 1.2-1.2 1.2H7.2L4.4 13.7v-2.2h-1.2C2.6 11.5 2 11 2 10.3V4.2z" stroke="currentColor" strokeWidth="1.3" strokeLinejoin="round" />
              <path d="M8 5.6v2.3M8 9.3v.1" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
            </svg>
            <span className="tk-topbtn__label">Report a problem</span>
          </button>
          <button
            type="button"
            className={`app-topbar__icon-btn app-topbar__docs-btn${activeView === 'docs' ? ' app-topbar__icon-btn--active' : ''}`}
            onClick={onToggleDocs}
            aria-label="Documentation"
            aria-pressed={activeView === 'docs'}
            title={activeView === 'docs' ? 'Close documentation' : 'Documentation'}
          >
            <svg width="16" height="16" viewBox="0 0 16 16" fill="none">
              <path
                d="M2.5 3.2c1.9-.7 3.7-.5 5.5.7v9.1c-1.8-1.2-3.6-1.4-5.5-.7V3.2zM13.5 3.2c-1.9-.7-3.7-.5-5.5.7v9.1c1.8-1.2 3.6-1.4 5.5-.7V3.2z"
                stroke="currentColor"
                strokeWidth="1.3"
                strokeLinejoin="round"
              />
            </svg>
          </button>
          <div className="app-notif" ref={notifRef}>
            <button
              type="button"
              className="app-topbar__icon-btn"
              onClick={toggleNotifPanel}
              aria-label="Notifications"
              aria-expanded={notifOpen}
              title="Notifications"
            >
              <svg width="16" height="16" viewBox="0 0 16 16" fill="none">
                <path
                  d="M8 1.5c-2 0-3.4 1.6-3.4 3.8v2.2c0 .5-.2 1-.5 1.4L3 10.3h10l-1.1-1.4c-.3-.4-.5-.9-.5-1.4V5.3C11.4 3.1 10 1.5 8 1.5z"
                  stroke="currentColor"
                  strokeWidth="1.3"
                  strokeLinejoin="round"
                />
                <path d="M6.5 12.5a1.5 1.5 0 003 0" stroke="currentColor" strokeWidth="1.3" />
              </svg>
              {unreadCount > 0 && <span className="app-topbar__notif-badge">{unreadCount > 99 ? '99+' : unreadCount}</span>}
            </button>
            {notifOpen && (
              <div className="app-notif__panel">
                <div className="app-notif__panel-header">Recent activity — this session</div>
                {recentJobs.length === 0 ? (
                  <div className="app-notif__empty">No submissions yet — run any tool and it&apos;ll show up here.</div>
                ) : (
                  recentJobs.map((job) => (
                    <div
                      key={job.id}
                      className="app-notif__row"
                      onClick={() => {
                        onNavigate(job.view)
                        setNotifOpen(false)
                      }}
                    >
                      <span className={`job-status-pill job-status-pill--${job.status}`}>{job.status}</span>
                      <div className="app-notif__row-text">
                        <div className="app-notif__row-label">{jobRowLabel(job)}</div>
                        <div className="app-notif__row-sub">{job.label}</div>
                      </div>
                      <div className="app-notif__row-time">{formatRelativeTime(job.endedAt ?? job.startedAt)}</div>
                    </div>
                  ))
                )}
              </div>
            )}
          </div>
          <UserMenu />
        </div>
        <main className="app-main">
          <header className="app-header">
            <h1>{title}</h1>
            {subtitle && <p>{subtitle}</p>}
          </header>
          <DataWarningBanner />
          {children}
        </main>
      </div>
    </div>
  )
}
