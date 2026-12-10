import type { ReactNode } from 'react'
import type { AppView } from '../layout/AppShell'
import { NAV_GROUPS } from '../layout/navConfig'
import type { NavGroupConfig, NavItemConfig } from '../layout/navConfig'

// What the Home page says about each tool and module. The names and icons come from navConfig.tsx (the
// sidebar's own data); only the one-line descriptions live here, written from each page's own subtitle in
// App.tsx's VIEW_META. A tool added to the sidebar without a line here still shows on Home, just without a
// description, so this list can never hide a tool.

export const TOOL_DESC: Partial<Record<AppView, string>> = {
  'mlos-qc': 'Spatial and attribute QC on a settlement list.',
  'mlos-duplicate-checker': 'Find likely-duplicate settlements within each ward and record a review decision.',
  'mlos-coordinate-review': 'Judge whether a settlement’s original coordinate should be kept.',
  'mlos-ops': 'Clean up, fix, or merge validated data into a master list.',
  'mlos-admin-standardize': 'Match state, LGA and ward names to the ward boundary, and see how many unique names were kept.',
  h2h: 'Coverage and visitation from GPS tracks against the gridded extent.',
  reach: 'Triangulate settlement visitation across data sources.',
  'device-tracking': 'Which teams and devices sent GPS tracks each day.',
  'contact-analysis': 'Compare a baseline list against previous rounds for contact and coverage.',
  'target-area': 'Generate voronoi and gridded target-area extents.',
  'target-area-buffer': 'Buffer-based target area from a planned list, for RES/RIC and nomadic activities.',
  'campaign-checkout': 'Bring a SpatiaLite checkout up to date with a new MLoS.',
  'compiler-tracks': 'Combine GPS track files into one GeoPackage.',
  'compiler-disaggregate': 'Split a master list into one Excel sheet per state, LGA or ward.',
  'compiler-lga-data': 'Merge per-LGA validation datasets into one.',
  'microplan-combine': 'Merge digitized microplan ward files into one workbook.',
  'microplan-daily-plan': 'Add Day 1, Day 2, … columns to a digitized micro plan.',
  'microplan-standardize': 'Standardize activity days and three-digit team codes, with a QC Review sheet.',
  'microplan-validate': 'Cross-check a DIP against its ward’s team allocation.',
  'microplan-merger': 'Merge each team’s DIP page with its guide map into LGA map books.',
  'microplan-generator': 'One print-ready PDF per field team, in batches by unique LGA.',
  'daily-report': 'Visitation summary for a single campaign day or cumulative to date.',
  'post-implementation': 'Per-LGA and ward-level charts for a completed campaign.',
  'uuid-checker': 'Check settlement UUIDs against the settlements table.',
  'uuid-generator': 'Generate new settlement UUIDs that are not in the MLoS or reserved.',
}

export const MODULE_DESC: Record<string, string> = {
  MLoS: 'Master List of Settlements: quality checks, duplicates, coordinates and clean-up.',
  Tracking: 'Settlement visitation, plus team and device tracking, from GPS data.',
  Campaign: 'Target areas for a campaign, and keeping the settlement checkout up to date.',
  Compiler: 'Combine GPS tracks and LGA data, or split a master list by state, LGA or ward.',
  Microplan: 'Digitized micro plans and daily implementation plans, from combining files to print-ready PDFs.',
  Reporting: 'Daily and post-implementation visitation reports.',
  'Data Access': 'Direct lookups against the settlements database, and new settlement UUIDs.',
}

// A module's icon is its first tool's icon, except Compiler, whose first tool (Tracks) shares a map icon
// with Target Area Generator.
const MODULE_ICON_OVERRIDE: Record<string, ReactNode> = {
  Compiler: (
    <svg viewBox="0 0 16 16" fill="none">
      <path d="M8 1l6.5 3.5L8 8 1.5 4.5 8 1z" stroke="currentColor" strokeWidth="1.3" strokeLinejoin="round" />
      <path d="M1.5 8L8 11.5 14.5 8M1.5 11.5L8 15l6.5-3.5" stroke="currentColor" strokeWidth="1.3" strokeLinejoin="round" />
    </svg>
  ),
}

export function moduleIcon(group: NavGroupConfig): ReactNode {
  return MODULE_ICON_OVERRIDE[group.label] ?? group.items[0]?.icon
}

export function findNavItem(view: AppView): NavItemConfig | undefined {
  for (const group of NAV_GROUPS) {
    const hit = group.items.find((item) => item.view === view)
    if (hit) return hit
  }
  return undefined
}

// The tools used most, shown above the module grid. Icons come from the sidebar's data.
export const QUICK_TOOLS: { view: AppView; title: string; sub: string }[] = [
  { view: 'mlos-qc', title: 'MLoS · QC & Validation', sub: 'Spatial and attribute QC on a settlement list' },
  { view: 'h2h', title: 'Gridded Settlement Analysis', sub: 'Coverage & visitation from GPS tracks vs. the gridded extent' },
  { view: 'reach', title: 'REACH Analysis', sub: 'Triangulate settlement visitation across data sources' },
  { view: 'uuid-checker', title: 'UUID Checker', sub: 'Check settlement GUIDs against the database' },
]
