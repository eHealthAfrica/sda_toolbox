import { useCanAccessAdmin } from '../../auth/access'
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
 * Admin — platform health, job history and housekeeping, for administrators only (who counts as one is
 * decided in src/auth/access.ts). Every tab stays mounted so a half-typed resolution note or a scrolled list
 * survives switching tabs; hidden tabs just stop polling.
 */
export default function AdminPage({ tab, onTabChange, onNavigate, active }: AdminPageProps) {
  const allowed = useCanAccessAdmin()

  if (!allowed) {
    return (
      <Card title="Admin is not available" sub="Your role does not include access to the Admin page.">
        <div style={{ fontSize: 12.5, color: 'var(--color-text-secondary)' }}>Ask an administrator if you need it.</div>
      </Card>
    )
  }

  const on = (key: AdminTab) => active && tab === key

  return (
    <div>
      <div className="admin-tabs" role="tablist" aria-label="Admin sections">
        {ADMIN_TABS.map((t) => (
          <button
            key={t.key}
            type="button"
            role="tab"
            id={`admin-tab-${t.key}`}
            aria-selected={tab === t.key}
            aria-controls={`admin-panel-${t.key}`}
            className={`admin-tabs__tab${tab === t.key ? ' admin-tabs__tab--active' : ''}`}
            onClick={() => onTabChange(t.key)}
          >
            {t.label}
          </button>
        ))}
      </div>

      <div role="tabpanel" id="admin-panel-dashboard" aria-labelledby="admin-tab-dashboard" hidden={tab !== 'dashboard'}>
        <DashboardPage active={on('dashboard')} onNavigate={onNavigate} onOpenReliability={() => onTabChange('reliability')} />
      </div>
      <div role="tabpanel" id="admin-panel-reliability" aria-labelledby="admin-tab-reliability" hidden={tab !== 'reliability'}>
        <ReliabilityPage active={on('reliability')} />
      </div>
      <div role="tabpanel" id="admin-panel-jobs" aria-labelledby="admin-tab-jobs" hidden={tab !== 'jobs'}>
        <JobsIncidentsTab active={on('jobs')} />
      </div>
      <div role="tabpanel" id="admin-panel-canary" aria-labelledby="admin-tab-canary" hidden={tab !== 'canary'}>
        <CanaryAlertsTab active={on('canary')} />
      </div>
      <div role="tabpanel" id="admin-panel-limits" aria-labelledby="admin-tab-limits" hidden={tab !== 'limits'}>
        <LimitsHealthTab active={on('limits')} />
      </div>
      <div role="tabpanel" id="admin-panel-dataChecks" aria-labelledby="admin-tab-dataChecks" hidden={tab !== 'dataChecks'}>
        <DataChecksTab active={on('dataChecks')} />
      </div>
      <div role="tabpanel" id="admin-panel-uuid" aria-labelledby="admin-tab-uuid" hidden={tab !== 'uuid'}>
        <UuidCacheTab active={on('uuid')} />
      </div>
    </div>
  )
}
