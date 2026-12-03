import type { AppView } from '../components/layout/navConfig'
import { NAV_GROUPS } from '../components/layout/navConfig'
import type { NavGroupConfig, NavItemConfig } from '../components/layout/navConfig'

// What the Documentation page shows. It is set by where the person was when they pressed the book icon:
//   a tool page             -> that tool only
//   Home with a module open -> the tools of that module only
//   anywhere else           -> everything
// and can be widened from the page itself ("All documentation").
export type DocsScope = { kind: 'all' } | { kind: 'module'; module: string } | { kind: 'tool'; view: AppView }

export function groupOf(view: AppView): NavGroupConfig | undefined {
  return NAV_GROUPS.find((group) => group.items.some((item) => item.view === view))
}

export function itemOf(view: AppView): NavItemConfig | undefined {
  for (const group of NAV_GROUPS) {
    const hit = group.items.find((item) => item.view === view)
    if (hit) return hit
  }
  return undefined
}

/** The modules, each with only the tools that fall inside the scope. */
export function groupsForScope(scope: DocsScope): NavGroupConfig[] {
  if (scope.kind === 'all') return NAV_GROUPS
  if (scope.kind === 'module') return NAV_GROUPS.filter((group) => group.label === scope.module)
  const group = groupOf(scope.view)
  return group ? [{ ...group, items: group.items.filter((item) => item.view === scope.view) }] : []
}

/** Ids of the database tables used by the tools in the groups, in the order of DB_TABLES. */
export function tableIdsFor(groups: NavGroupConfig[], used: (view: AppView) => { id: string }[]): string[] {
  const ids = new Set<string>()
  for (const group of groups) for (const item of group.items) for (const ref of used(item.view)) ids.add(ref.id)
  return [...ids]
}
