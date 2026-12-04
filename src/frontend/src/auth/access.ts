// Who may see what. Today the Toolbox has no login, so every visitor is treated as an admin and the
// Admin page is visible to all. When login and roles arrive, this file is the only place that changes:
// make useCurrentRole() return the signed-in user's role and the sidebar, the jump menu and the Admin
// page all follow.
//
// Hiding the page in the browser is a convenience, not security. When roles ship, the admin routes on
// the backend (/jobs/*, /incidents, /alerts, /uuid_cache and the rest of toolbox/job_tracker) must check
// the role too, because anyone can call an API URL directly.

export type Role = 'admin' | 'analyst'

// Roles that may open the Admin page.
const ADMIN_ROLES: readonly Role[] = ['admin']

// TODO(login): replace with the signed-in user's role (from an auth context or the session).
export function useCurrentRole(): Role {
  return 'admin'
}

export function canAccessAdmin(role: Role): boolean {
  return ADMIN_ROLES.includes(role)
}

export function useCanAccessAdmin(): boolean {
  return canAccessAdmin(useCurrentRole())
}
