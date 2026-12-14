import type { ReactNode } from 'react'

// The sidebar's navigation data, kept apart from AppShell.tsx so the Home page
// (module cards) and the shell (sidebar, jump menu) read the same groups and
// can never drift out of sync. AppShell re-exports AppView, so the pages that
// import it from there keep working.
//
// 'dashboard' is the Home page's key: the key stayed the same when the page
// was renamed, so nothing that navigates to it had to change.
//
// 'docs' is the Documentation page: it is opened with the book icon in the top bar, so it has no sidebar item
// (and no entry in the jump menu or in VIEW_NAV_LABELS).
//
// 'reliability' is no longer a view of its own: it is a tab of the Admin page
// (components/admin/AdminPage.tsx).

export type AppView =
  | 'dashboard'
  | 'h2h'
  | 'mlos-qc'
  | 'mlos-duplicate-checker'
  | 'mlos-coordinate-review'
  | 'mlos-ops'
  | 'mlos-admin-standardize'
  | 'uuid-checker'
  | 'uuid-generator'
  | 'reach'
  | 'device-tracking'
  | 'contact-analysis'
  | 'target-area'
  | 'target-area-buffer'
  | 'campaign-checkout'
  | 'microplan-combine'
  | 'microplan-daily-plan'
  | 'microplan-standardize'
  | 'microplan-validate'
  | 'microplan-merger'
  | 'microplan-generator'
  | 'compiler-tracks'
  | 'compiler-disaggregate'
  | 'compiler-lga-data'
  | 'daily-report'
  | 'post-implementation'
  | 'admin'
  | 'docs'

export interface NavItemConfig {
  view: AppView
  label: string
  badge?: string
  icon: ReactNode
}

export interface NavGroupConfig {
  label: string
  items: NavItemConfig[]
}

// The ungrouped "Dashboard" item at the very top of the sidebar, same as the
// mockup — it sits outside every module group, so it's rendered separately
// below rather than folded into NAV_GROUPS.
export const DASHBOARD_ITEM: NavItemConfig = {
  view: 'dashboard',
  label: 'Home',
  icon: (
    <svg viewBox="0 0 16 16" fill="none">
      <path d="M2 7.2L8 2l6 5.2V14H10V9.8H6V14H2V7.2z" stroke="currentColor" strokeWidth="1.4" strokeLinejoin="round" />
    </svg>
  ),
}

// Admin is not one of the tool groups: it is pinned under them in the sidebar
// and only shown to roles that pass canAccessAdmin() (src/auth/access.ts).
export const ADMIN_ITEM: NavItemConfig = {
  view: 'admin',
  label: 'Admin',
  icon: (
    <svg viewBox="0 0 16 16" fill="none">
      <path d="M8 1.4l5.6 2v4.2c0 3.2-2.3 5.6-5.6 7-3.3-1.4-5.6-3.8-5.6-7V3.4L8 1.4z" stroke="currentColor" strokeWidth="1.4" strokeLinejoin="round" />
      <path d="M5.6 8l1.7 1.7L10.6 6.4" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  ),
}

// Icons and grouping are carried over 1:1 from the approved mockup's sidebar
// (sda_toolbox_frontend_design/mockup.html — MLoS / Tracking / Campaign /
// Compiler / Microplan / Reporting / Data Access groups), restricted to the
// AppViews that actually have a real page here. Two icons (DIP + Map Merger,
// DIP Generator) don't exist in this app's group yet in the mockup's
// original Microplan group either — they were added to the mockup after —
// so those two are pulled from the same mockup file's later markup rather
// than invented fresh, keeping the same thin-stroke 16x16 icon language.
export const NAV_GROUPS: NavGroupConfig[] = [
  {
    label: 'MLoS',
    items: [
      {
        view: 'mlos-qc',
        label: 'QC & Validation',
        icon: (
          <svg viewBox="0 0 16 16" fill="none">
            <path
              d="M8 1c-2.8 0-5 2.1-5 4.9C3 9.5 8 15 8 15s5-5.5 5-9.1C13 3.1 10.8 1 8 1z"
              stroke="currentColor"
              strokeWidth="1.4"
            />
            <circle cx="8" cy="5.7" r="1.6" stroke="currentColor" strokeWidth="1.4" />
          </svg>
        ),
      },
      {
        view: 'mlos-duplicate-checker',
        label: 'Duplicate Checker',
        badge: 'new',
        icon: (
          <svg viewBox="0 0 16 16" fill="none">
            <rect x="2" y="2" width="9" height="9" rx="1.3" stroke="currentColor" strokeWidth="1.3" />
            <rect x="5" y="5" width="9" height="9" rx="1.3" stroke="currentColor" strokeWidth="1.3" />
          </svg>
        ),
      },
      {
        view: 'mlos-coordinate-review',
        label: 'Coordinate Review',
        badge: 'new',
        icon: (
          <svg viewBox="0 0 16 16" fill="none">
            <circle cx="8" cy="8" r="2.2" stroke="currentColor" strokeWidth="1.4" />
            <path d="M8 1v2.6M8 12.4V15M1 8h2.6M12.4 8H15" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
          </svg>
        ),
      },
      {
        view: 'mlos-ops',
        label: 'Standardize / Fixer / Update',
        icon: (
          <svg viewBox="0 0 16 16" fill="none">
            <path
              d="M8 1c-2.8 0-5 2.1-5 4.9C3 9.5 8 15 8 15s5-5.5 5-9.1C13 3.1 10.8 1 8 1z"
              stroke="currentColor"
              strokeWidth="1.4"
            />
          </svg>
        ),
      },
      {
        view: 'mlos-admin-standardize',
        label: 'Standardize Admin Names',
        badge: 'new',
        icon: (
          <svg viewBox="0 0 16 16" fill="none">
            <path d="M2 4h12M2 8h8M2 12h5" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
            <path d="M11 11l1.6 1.6L15 10" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        ),
      },
    ],
  },
  {
    label: 'Tracking',
    items: [
      {
        view: 'h2h',
        label: 'Gridded H2H Tracking',
        icon: (
          <svg viewBox="0 0 16 16" fill="none">
            <circle cx="8" cy="8" r="1.8" fill="currentColor" />
            <circle cx="3" cy="4" r="1.3" fill="currentColor" opacity=".55" />
            <circle cx="13" cy="3.5" r="1.3" fill="currentColor" opacity=".55" />
            <circle cx="13" cy="12.5" r="1.3" fill="currentColor" opacity=".55" />
            <circle cx="3.5" cy="12" r="1.3" fill="currentColor" opacity=".55" />
          </svg>
        ),
      },
      {
        view: 'reach',
        label: 'REACH Analysis',
        icon: (
          <svg viewBox="0 0 16 16" fill="none">
            <path
              d="M8 1.5l1.8 3.7 4.1.6-3 2.9.7 4.1L8 10.9l-3.6 1.9.7-4.1-3-2.9 4.1-.6L8 1.5z"
              stroke="currentColor"
              strokeWidth="1.3"
              strokeLinejoin="round"
            />
          </svg>
        ),
      },
      {
        view: 'device-tracking',
        label: 'Team & Device Tracking',
        badge: 'new',
        icon: (
          <svg viewBox="0 0 16 16" fill="none">
            <rect x="4.5" y="1.5" width="7" height="13" rx="1.6" stroke="currentColor" strokeWidth="1.3" />
            <path d="M7 12.2h2" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" />
            <path d="M6.2 5.2c.5-.9 1.1-1.3 1.8-1.3s1.3.4 1.8 1.3M6.8 7.4c.3-.5.7-.8 1.2-.8s.9.3 1.2.8" stroke="currentColor" strokeWidth="1.2" strokeLinecap="round" />
          </svg>
        ),
      },
      {
        view: 'contact-analysis',
        label: 'Contact Analysis',
        icon: (
          <svg viewBox="0 0 16 16" fill="none">
            <circle cx="5.5" cy="5.5" r="2.3" stroke="currentColor" strokeWidth="1.3" />
            <circle cx="11" cy="10.5" r="2.3" stroke="currentColor" strokeWidth="1.3" />
            <path d="M7.3 6.9l2.4 2.2" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" />
          </svg>
        ),
      },
    ],
  },
  {
    label: 'Campaign',
    items: [
      {
        view: 'target-area',
        label: 'Target Area Generator',
        icon: (
          <svg viewBox="0 0 16 16" fill="none">
            <path
              d="M1 3l5-1.5 4 1.5 5-1.5v11l-5 1.5-4-1.5-5 1.5V3z"
              stroke="currentColor"
              strokeWidth="1.3"
              strokeLinejoin="round"
            />
          </svg>
        ),
      },
      {
        view: 'target-area-buffer',
        label: 'Target Area · Buffer',
        icon: (
          <svg viewBox="0 0 16 16" fill="none">
            <circle cx="8" cy="8" r="2.4" stroke="currentColor" strokeWidth="1.3" />
            <circle cx="8" cy="8" r="6" stroke="currentColor" strokeWidth="1.3" strokeDasharray="1.5 1.7" />
          </svg>
        ),
      },
      {
        view: 'campaign-checkout',
        label: 'Checkout Update',
        badge: 'new',
        icon: (
          <svg viewBox="0 0 16 16" fill="none">
            <path d="M8 1.5v8M4.8 6.8L8 10l3.2-3.2" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" />
            <path d="M2 10.5v2.2c0 .7.6 1.3 1.3 1.3h9.4c.7 0 1.3-.6 1.3-1.3v-2.2" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
          </svg>
        ),
      },
    ],
  },
  {
    label: 'Compiler',
    items: [
      {
        view: 'compiler-tracks',
        label: 'Tracks',
        icon: (
          <svg viewBox="0 0 16 16" fill="none">
            <path
              d="M1 3l5-1.5 4 1.5 5-1.5v11l-5 1.5-4-1.5-5 1.5V3z"
              stroke="currentColor"
              strokeWidth="1.3"
              strokeLinejoin="round"
            />
          </svg>
        ),
      },
      {
        view: 'compiler-disaggregate',
        label: 'Disaggregate MLoS',
        icon: (
          <svg viewBox="0 0 16 16" fill="none">
            <rect x="2.5" y="1.5" width="11" height="13" rx="1.2" stroke="currentColor" strokeWidth="1.3" />
            <path d="M2.5 5.5h11M2.5 9.5h11" stroke="currentColor" strokeWidth="1.2" />
          </svg>
        ),
      },
      {
        view: 'compiler-lga-data',
        label: 'Combine LGA Data',
        icon: (
          <svg viewBox="0 0 16 16" fill="none">
            <rect x="2" y="2" width="5.5" height="7" rx="1" stroke="currentColor" strokeWidth="1.4" />
            <rect x="8.5" y="2" width="5.5" height="7" rx="1" stroke="currentColor" strokeWidth="1.4" />
            <path d="M2 12.5h12" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
          </svg>
        ),
      },
    ],
  },
  {
    label: 'Microplan',
    items: [
      {
        view: 'microplan-combine',
        label: 'Combine DMP Files',
        icon: (
          <svg viewBox="0 0 16 16" fill="none">
            <rect x="1.5" y="2.5" width="13" height="12" rx="1.5" stroke="currentColor" strokeWidth="1.4" />
            <path d="M1.5 6h13M5 1.2v2.6M11 1.2v2.6" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
          </svg>
        ),
      },
      {
        view: 'microplan-daily-plan',
        label: 'Expand Daily Plan',
        badge: 'new',
        icon: (
          <svg viewBox="0 0 16 16" fill="none">
            <rect x="1.5" y="2.5" width="13" height="12" rx="1.5" stroke="currentColor" strokeWidth="1.4" />
            <path d="M1.5 6h13M5.5 6v8.5M9.5 6v8.5" stroke="currentColor" strokeWidth="1.2" strokeLinecap="round" />
          </svg>
        ),
      },
      {
        view: 'microplan-standardize',
        label: 'Standardize DIP',
        badge: 'new',
        icon: (
          <svg viewBox="0 0 16 16" fill="none">
            <path d="M2 4h12M2 8h12M2 12h12" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
            <path d="M4.5 2.5v3M8 6.5v3M11.5 10.5v3" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
          </svg>
        ),
      },
      {
        view: 'microplan-validate',
        label: 'Validate DIP',
        icon: (
          <svg viewBox="0 0 16 16" fill="none">
            <path d="M2.5 8.5l3.5 3.5 7-8" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        ),
      },
      {
        view: 'microplan-merger',
        label: 'DIP + Map Merger',
        icon: (
          <svg viewBox="0 0 16 16" fill="none">
            <rect x="2" y="2" width="5.5" height="7" rx="1" stroke="currentColor" strokeWidth="1.4" />
            <rect x="8.5" y="2" width="5.5" height="7" rx="1" stroke="currentColor" strokeWidth="1.4" />
            <path d="M2 12.5h12" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
          </svg>
        ),
      },
      {
        view: 'microplan-generator',
        label: 'DIP Generator',
        icon: (
          <svg viewBox="0 0 16 16" fill="none">
            <rect x="2.5" y="1.5" width="8" height="11" rx="1.2" stroke="currentColor" strokeWidth="1.4" />
            <path d="M5 5h3.5M5 7.5h3.5M5 10h2" stroke="currentColor" strokeWidth="1.2" strokeLinecap="round" />
            <path d="M11.5 6l2 2-2 2" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        ),
      },
    ],
  },
  {
    label: 'Reporting',
    items: [
      {
        view: 'daily-report',
        label: 'Daily Report',
        badge: 'new',
        icon: (
          <svg viewBox="0 0 16 16" fill="none">
            <path d="M2 14V6M7 14V2M12 14V9" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
          </svg>
        ),
      },
      {
        view: 'post-implementation',
        label: 'Post Implementation Report',
        badge: 'new',
        icon: (
          <svg viewBox="0 0 16 16" fill="none">
            <path d="M8 1.5A6.5 6.5 0 1114.5 8" stroke="currentColor" strokeWidth="1.4" />
            <path d="M8 4.5v3.8l2.6 1.5" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" />
            <path d="M2 14V9.5M6 14V6.5M10 14V11" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" opacity=".6" />
          </svg>
        ),
      },
    ],
  },
  {
    label: 'Data Access',
    items: [
      {
        view: 'uuid-checker',
        label: 'UUID Checker',
        icon: (
          <svg viewBox="0 0 16 16" fill="none">
            <ellipse cx="8" cy="3.2" rx="6" ry="2.1" stroke="currentColor" strokeWidth="1.4" />
            <path
              d="M2 3.2v9.6c0 1.16 2.7 2.1 6 2.1s6-.94 6-2.1V3.2M2 8c0 1.16 2.7 2.1 6 2.1s6-.94 6-2.1"
              stroke="currentColor"
              strokeWidth="1.4"
            />
          </svg>
        ),
      },
      {
        view: 'uuid-generator',
        label: 'UUID Generator',
        badge: 'new',
        icon: (
          <svg viewBox="0 0 16 16" fill="none">
            <rect x="1.5" y="3" width="13" height="10" rx="2" stroke="currentColor" strokeWidth="1.4" />
            <path d="M8 5.5v5M5.5 8h5" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
          </svg>
        ),
      },
    ],
  },
]

// One label per view, from the same data the sidebar renders, so the
// notification panel's tool names can never drift from the sidebar's.
export const VIEW_NAV_LABELS: Partial<Record<AppView, string>> = Object.fromEntries(
  [DASHBOARD_ITEM, ADMIN_ITEM, ...NAV_GROUPS.flatMap((group) => group.items)].map((item) => [item.view, item.label]),
)
