// Who may see what. The role comes from the signed-in user (AuthContext); this file turns it into the questions
// the screens ask: may this person open Admin, and which Admin tabs do they get?
//
//   admin    everything, including the Users and Tickets tabs
//   manager  the tools, and the Admin page with its Reliability tab only
//   analyst  the tools only; the Admin item is not shown
//
// Hiding a page in the browser is a convenience, not security. The same rules are enforced on the server for
// every request (toolbox/auth/policy.py), so calling an admin URL directly is refused for a role without it.

import type { AdminTab } from '../components/admin/adminTabs'
import type { Role } from '../types/auth'
import { useAuth } from './AuthContext'

export type { Role } from '../types/auth'

export const ROLE_LABELS: Record<Role, string> = {
  admin: 'Administrator',
  manager: 'Manager',
  analyst: 'Data analyst',
}

const ADMIN_TABS_BY_ROLE: Record<Role, readonly AdminTab[]> = {
  admin: ['dashboard', 'reliability', 'jobs', 'canary', 'limits', 'dataChecks', 'uuid', 'users', 'tickets'],
  manager: ['reliability'],
  analyst: [],
}

// Nobody signed in (should not be on screen at all) gets the least access.
// A role the app does not know (a row typed in by hand with another spelling) also gets the least access.
export function useCurrentRole(): Role {
  const { user } = useAuth()
  const role = user?.role
  return role === 'admin' || role === 'manager' || role === 'analyst' ? role : 'analyst'
}

export function adminTabsFor(role: Role): readonly AdminTab[] {
  return ADMIN_TABS_BY_ROLE[role] ?? []
}

export function canAccessAdmin(role: Role): boolean {
  return adminTabsFor(role).length > 0
}

export function useCanAccessAdmin(): boolean {
  return canAccessAdmin(useCurrentRole())
}
