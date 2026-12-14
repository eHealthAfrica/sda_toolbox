// The Admin page's tabs, in display order. App.tsx keeps the selected tab in its own state so other pages
// can open Admin on a given tab (the reliability card on Admin → Dashboard does). Which of them a person gets
// depends on their role: see adminTabsFor in src/auth/access.ts.
export type AdminTab = 'dashboard' | 'reliability' | 'jobs' | 'canary' | 'limits' | 'dataChecks' | 'uuid' | 'users' | 'tickets'

export const ADMIN_TABS: { key: AdminTab; label: string }[] = [
  { key: 'dashboard', label: 'Dashboard' },
  { key: 'reliability', label: 'Reliability' },
  { key: 'jobs', label: 'Jobs & incidents' },
  { key: 'canary', label: 'Canary & alerts' },
  { key: 'limits', label: 'Limits & health' },
  { key: 'dataChecks', label: 'Data checks' },
  { key: 'uuid', label: 'UUID cache' },
  { key: 'users', label: 'Users' },
  { key: 'tickets', label: 'Tickets' },
]
