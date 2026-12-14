import { adminTabsFor, useCurrentRole } from '../../auth/access'
import DashboardPage from '../dashboard/DashboardPage'
import type { AppView } from '../layout/AppShell'
import ReliabilityPage from '../reliability/ReliabilityPage'
import { Card } from '../reliability/reliabilityShared'
import { ADMIN_TABS } from './adminTabs'
import type { AdminTab } from './adminTabs'
import CanaryAlertsTab from './CanaryAlertsTab'
import DataChecksTab from './DataChecksTab'
import JobsIncidentsTab from './JobsIncidentsTab'
import LimitsHealthTab from './LimitsHealthTab'
import TicketsTab from '../tickets/TicketsTab'
import UsersTab from './UsersTab'
import UuidCacheTab from './UuidCacheTab'

interface AdminPageProps {
  tab: AdminTab
  onTabChange: (tab: AdminTab) => void
  onNavigate: (view: AppView) => void
  // True while the Admin view is on screen. App.tsx keeps every page mounted, so each tab polls only when
  // Admin is open and that tab is the selected one.
  active: boolean
}

/**
 * Admin — platform health, job history, users and housekeeping. An administrator gets every tab; a manager gets
 * the Reliability tab only; an analyst gets nothing (src/auth/access.ts; the server enforces the same split).
 * Every tab the person has stays mounted so a half-typed resolution note or a scrolled list survives switching
 * tabs; hidden tabs just stop polling.
 */
export default function AdminPage({ tab, onTabChange, onNavigate, active }: AdminPageProps) {
  const role = useCurrentRole()
  const permitted = adminTabsFor(role)

  if (permitted.length === 0) {
    return (
      <Card title="Admin is not available" sub="Your role does not include access to the Admin page.">
        <div style={{ fontSize: 12.5, color: 'var(--color-text-secondary)' }}>Ask an administrator if you need it.</div>
      </Card>
    )
  }

  // A person who is not allowed the selected tab (a manager after the page was left on Dashboard) gets their first.
  const current: AdminTab = permitted.includes(tab) ? tab : permitted[0]
  const on = (key: AdminTab) => active && current === key
  const has = (key: AdminTab) => permitted.includes(key)

  return (
    <div>
      <div className="admin-tabs" role="tablist" aria-label="Admin sections">
        {ADMIN_TABS.filter((t) => has(t.key)).map((t) => (
          <button
            key={t.key}
            type="button"
            role="tab"
            id={`admin-tab-${t.key}`}
            aria-selected={current === t.key}
            aria-controls={`admin-panel-${t.key}`}
            className={`admin-tabs__tab${current === t.key ? ' admin-tabs__tab--active' : ''}`}
            onClick={() => onTabChange(t.key)}
          >
            {t.label}
          </button>
        ))}
      </div>

      {has('dashboard') && (
        <div role="tabpanel" id="admin-panel-dashboard" aria-labelledby="admin-tab-dashboard" hidden={current !== 'dashboard'}>
          <DashboardPage active={on('dashboard')} onNavigate={onNavigate} onOpenReliability={() => onTabChange('reliability')} />
        </div>
      )}
      {has('reliability') && (
        <div role="tabpanel" id="admin-panel-reliability" aria-labelledby="admin-tab-reliability" hidden={current !== 'reliability'}>
          <ReliabilityPage active={on('reliability')} />
        </div>
      )}
      {has('jobs') && (
        <div role="tabpanel" id="admin-panel-jobs" aria-labelledby="admin-tab-jobs" hidden={current !== 'jobs'}>
          <JobsIncidentsTab active={on('jobs')} />
        </div>
      )}
      {has('canary') && (
        <div role="tabpanel" id="admin-panel-canary" aria-labelledby="admin-tab-canary" hidden={current !== 'canary'}>
          <CanaryAlertsTab active={on('canary')} />
        </div>
      )}
      {has('limits') && (
        <div role="tabpanel" id="admin-panel-limits" aria-labelledby="admin-tab-limits" hidden={current !== 'limits'}>
          <LimitsHealthTab active={on('limits')} />
        </div>
      )}
      {has('dataChecks') && (
        <div role="tabpanel" id="admin-panel-dataChecks" aria-labelledby="admin-tab-dataChecks" hidden={current !== 'dataChecks'}>
          <DataChecksTab active={on('dataChecks')} />
        </div>
      )}
      {has('uuid') && (
        <div role="tabpanel" id="admin-panel-uuid" aria-labelledby="admin-tab-uuid" hidden={current !== 'uuid'}>
          <UuidCacheTab active={on('uuid')} />
        </div>
      )}
      {has('users') && (
        <div role="tabpanel" id="admin-panel-users" aria-labelledby="admin-tab-users" hidden={current !== 'users'}>
          <UsersTab active={on('users')} />
        </div>
      )}
      {has('tickets') && (
        <div role="tabpanel" id="admin-panel-tickets" aria-labelledby="admin-tab-tickets" hidden={current !== 'tickets'}>
          <TicketsTab active={on('tickets')} />
        </div>
      )}
    </div>
  )
}
