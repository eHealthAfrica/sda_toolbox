import { useCallback, useEffect, useState } from 'react'
import AppShell from './components/layout/AppShell'
import type { AppView } from './components/layout/AppShell'
import { NAV_GROUPS, VIEW_NAV_LABELS } from './components/layout/navConfig'
import DocsPage from './docs/DocsPage'
import type { DocsScope } from './docs/DocsPage'
import HomePage from './components/dashboard/HomePage'
import AdminPage from './components/admin/AdminPage'
import type { AdminTab } from './components/admin/adminTabs'
import { adminTabsFor, useCanAccessAdmin, useCurrentRole } from './auth/access'
import { TicketsProvider, useTickets } from './components/tickets/TicketsContext'
import H2HTrackingPage from './components/h2h/H2HTrackingPage'
import MlosQcPage from './components/mlos/MlosQcPage'
import DuplicateCheckerPage from './components/mlos/DuplicateCheckerPage'
import CoordinateReviewPage from './components/mlos/CoordinateReviewPage'
import MlosOpsPage from './components/mlosOps/MlosOpsPage'
import AdminStandardizePage from './components/mlosAdmin/AdminStandardizePage'
import UuidCheckerPage from './components/uuidChecker/UuidCheckerPage'
import UuidGeneratorPage from './components/uuidGenerator/UuidGeneratorPage'
import ReachAnalysisPage from './components/reach/ReachAnalysisPage'
import DeviceTrackingPage from './components/deviceTracking/DeviceTrackingPage'
import ContactAnalysisPage from './components/contactAnalysis/ContactAnalysisPage'
import PostImplementationPage from './components/postImplementation/PostImplementationPage'
import TargetAreaPage from './components/targetArea/TargetAreaPage'
import TargetAreaBufferPage from './components/targetArea/TargetAreaBufferPage'
import CheckoutPage from './components/checkout/CheckoutPage'
import MicroplanCombinePage from './components/microplan/MicroplanCombinePage'
import DailyPlanPage from './components/dailyPlan/DailyPlanPage'
import DipStandardizePage from './components/dipStandardize/DipStandardizePage'
import ValidateDipPage from './components/microplanValidate/ValidateDipPage'
import DipMergerPage from './components/dipMapMerger/DipMergerPage'
import DipGeneratorPage from './components/dipGenerator/DipGeneratorPage'
import TracksPage from './components/compilerTracks/TracksPage'
import DisaggregatePage from './components/compilerDisaggregate/DisaggregatePage'
import LgaDataPage from './components/compilerLgaData/LgaDataPage'
import DailyReportPage from './components/dailyReport/DailyReportPage'

const VIEW_META: Record<AppView, { title: string; subtitle: string }> = {
  dashboard: {
    title: 'Home',
    subtitle: 'Your workspace for routine data tasks.',
  },
  h2h: {
    title: 'H2H Settlement Tracking',
    subtitle:
      'POST /tracking/gridded — validate house-to-house settlement coverage from GPS tracks against the planned settlement list.',
  },
  'mlos-qc': {
    title: 'MLoS · QC & Validation',
    subtitle: 'POST /qc/validation — comprehensive spatial and attribute QC on a master list of settlements.',
  },
  'mlos-duplicate-checker': {
    title: 'MLoS · Duplicate Checker',
    subtitle:
      'POST /duplicate-deep-search/ — find pairs of likely-duplicate settlements within each ward by name similarity and coordinate distance, and record a review decision for each.',
  },
  'mlos-coordinate-review': {
    title: 'MLoS · Coordinate Review',
    subtitle:
      'POST /coordinate_review/ — judge whether a settlement’s original coordinate should be kept, using agreement between sources (not a per-source pass/fail score) as the guide for the analyst.',
  },
  'mlos-ops': {
    title: 'MLoS · Standardize / Fixer / Update',
    subtitle:
      'POST /qc/standardize · PATCH /qc/fixer · PATCH /mlos/validation — clean up, fix, or merge validated data into a master list, with a before/after comparison of what changed.',
  },
  'mlos-admin-standardize': {
    title: 'MLoS · Standardize Admin Names',
    subtitle:
      'POST /qc/standardize/admin — standardize the state, LGA and ward names of a master list to the ward boundary, with an ingest note that compares the unique states, LGAs and wards before and after.',
  },
  'uuid-checker': {
    title: 'UUID Checker',
    subtitle: 'GET /uuid_check + POST /uuid_batch_checker — check settlement UUIDs (eha_guid) against the settlements table.',
  },
  'uuid-generator': {
    title: 'UUID Generator',
    subtitle:
      'GET /uuid_generate — new settlement UUIDs (eha_guid), checked against the settlements table and the reservations, and reserved for you.',
  },
  reach: {
    title: 'REACH Analysis',
    subtitle: 'POST /validation — triangulate settlement visitation across multiple campaign data sources and methods.',
  },
  'device-tracking': {
    title: 'Team & Device Tracking',
    subtitle:
      'POST /tracking/devices — review which teams and devices sent GPS tracks each day: deployment, reporting, missed work days, device and work-rate flags, and invalid or shared team codes.',
  },
  'contact-analysis': {
    title: 'Contact Analysis',
    subtitle:
      'POST /contact_analysis — compare a baseline settlement list against previous campaign rounds to measure contact and coverage over time.',
  },
  'target-area': {
    title: 'Target Area Generator',
    subtitle: 'POST /ta/generate_ta — generate voronoi and gridded target-area extents from a master list of settlements.',
  },
  'target-area-buffer': {
    title: 'Target Area · Buffer',
    subtitle:
      'POST /ta/generate_ta/buffer — generate a buffer-based voronoi and gridded target area directly from a planned settlement list, for RES/RIC and Nomadic vaccination activities.',
  },
  'campaign-checkout': {
    title: 'Campaign · Checkout Update',
    subtitle:
      'POST /campaign/checkout — bring a versioned SpatiaLite checkout up to date with a new MLoS: changed settlements are updated, new ones added and ones no longer in the MLoS removed, then download the updated database.',
  },
  'microplan-combine': {
    title: 'Microplan · Combine DMP Files',
    subtitle:
      'POST /aggregator/dmp/combine — merge digitized microplan ward files into one settlement list and one special-places list, with a coverage summary of what was assembled.',
  },
  'microplan-daily-plan': {
    title: 'Microplan · Expand Daily Plan',
    subtitle:
      'POST /microplan — add a Day 1, Day 2, … column to a digitized micro plan (DIP), with “Yes” where the activity runs that day, and download it as a CSV.',
  },
  'microplan-standardize': {
    title: 'Microplan · Standardize DIP',
    subtitle:
      'POST /microplan/standardize — rewrite a digitized micro plan’s activity day column as “Day 1, 3” and its team codes as three-digit codes (one row per team), then download it as an Excel workbook with a QC Review sheet.',
  },
  'microplan-validate': {
    title: 'Microplan · Validate DIP',
    subtitle:
      "POST /dip/validator — cross-check a compiled Daily Implementation Plan against its ward's allocated field-team distribution: team-code coverage, per-ward staffing shortfalls, and per-team day-of-activity completeness.",
  },
  'microplan-merger': {
    title: 'Microplan · DIP + Map Merger',
    subtitle:
      "POST /dip/merger — interleave each field team's Daily Implementation Plan page with its Team Guide catchment-map page into one page-book PDF per LGA, zipped together as the LGA Map Book.",
  },
  'microplan-generator': {
    title: 'Microplan · DIP Generator',
    subtitle:
      "POST /dip/generator — turn a compiled Daily Implementation Plan into one print-ready PDF per field team (though turning on the Team Allocation cross-check today crashes every batch instead of validating it — see the caveat on the page).",
  },
  'compiler-tracks': {
    title: 'Compiler · Tracks',
    subtitle:
      'POST /compiler/tracks — combine individual GPS track files into one geospatial dataset, optionally clipped to a state boundary, and download it as a GeoPackage.',
  },
  'compiler-disaggregate': {
    title: 'Compiler · Disaggregate MLoS',
    subtitle:
      'POST /compiler/disaggregate — split a Master List of Settlements into one Excel sheet per State, LGA or Ward, each formatted with borders and data-validation rules.',
  },
  'compiler-lga-data': {
    title: 'Compiler · Combine LGA Data',
    subtitle:
      'POST /compiler/lga_data — merge per-LGA validation datasets into one combined dataset.',
  },
  'daily-report': {
    title: 'Reporting · Daily Report',
    subtitle:
      'POST /reports/daily — bar-chart summary and LGA breakdown of visitation status for a single campaign day, and/or its cumulative status to date (though as written the route is blocked by three separate bugs before any of that can run — see the caveat on the page).',
  },
  'post-implementation': {
    title: 'Reporting · Post Implementation Report',
    subtitle:
      'POST /reports/post — per-LGA summary pie charts and ward-level breakdown bar charts across a campaign settlement list, rendered live from the Plotly figures the backend returns.',
  },
  admin: {
    title: 'Admin',
    subtitle: 'Platform health, job history, users and housekeeping for the Toolbox. Administrators see every tab, managers see Reliability, and analysts do not see this page.',
  },
  // The title and subtitle of this one follow the scope of the page; see docsMeta() below.
  docs: {
    title: 'Documentation',
    subtitle: 'How to use every tool, and the database tables each one needs.',
  },
}

function docsMeta(scope: DocsScope): { title: string; subtitle: string } {
  if (scope.kind === 'tool') {
    return {
      title: `Documentation · ${VIEW_NAV_LABELS[scope.view] ?? 'Tool'}`,
      subtitle: 'How to use this tool, what it needs before you start, and what it gives back.',
    }
  }
  if (scope.kind === 'module') {
    return {
      title: `Documentation · ${scope.module}`,
      subtitle: `How to use the tools in the ${scope.module} module, and the database tables they need.`,
    }
  }
  return VIEW_META.docs
}


// Every view below is always mounted — App.tsx used to conditionally render
// only the active page ({view === 'x' && <XPage/>}), which unmounted every
// other page's component on navigation and threw away its state (an
// in-progress upload, a fetched result, a chosen filter). Switching to
// "mount everything, toggle visibility with CSS" (view/view--active in
// App.css) fixes that: navigate away mid-operation and back, and the page
// is exactly as it was. This is the same approach the approved
// design/mockup.html already uses for its own view switching (.view /
// .view.active), just expressed as React state instead of DOM class
// toggling from onclick handlers.
function viewClass(view: AppView, current: AppView) {
  return `view${view === current ? ' view--active' : ''}`
}

function AppContent() {
  const [view, setView] = useState<AppView>('dashboard')
  const role = useCurrentRole()
  // The first tab the person's role gets: Dashboard for an administrator, Reliability for a manager.
  const [adminTab, setAdminTab] = useState<AdminTab>(() => adminTabsFor(role)[0] ?? 'dashboard')
  const canOpenAdmin = useCanAccessAdmin()
  // The module that is open on Home (or null), the scope of the Documentation page, and the page to go
  // back to when it is closed.
  const [homeModule, setHomeModule] = useState<string | null>(null)
  const [docsScope, setDocsScope] = useState<DocsScope>({ kind: 'all' })
  const [docsReturn, setDocsReturn] = useState<AppView>('dashboard')
  const meta = view === 'docs' ? docsMeta(docsScope) : VIEW_META[view]

  // Every navigation goes through here, so a role without Admin access cannot reach the page by any route
  // (sidebar, jump menu, a notification row).
  function navigate(next: AppView) {
    if (next === 'admin' && !canOpenAdmin) return
    setView(next)
  }

  // The book icon. What the documentation shows follows where the person is: a tool page -> that tool,
  // Home with a module open -> that module's tools, anywhere else -> everything.
  function scopeFor(current: AppView): DocsScope {
    if (current === 'dashboard') return homeModule ? { kind: 'module', module: homeModule } : { kind: 'all' }
    const isTool = NAV_GROUPS.some((group) => group.items.some((item) => item.view === current))
    return isTool ? { kind: 'tool', view: current } : { kind: 'all' }
  }

  function toggleDocs() {
    if (view === 'docs') {
      setView(docsReturn)
      return
    }
    setDocsReturn(view)
    setDocsScope(scopeFor(view))
    setView('docs')
  }

  const closeDocs = useCallback(() => setView(docsReturn), [docsReturn])

  // A link to a ticket (from a Slack post) takes an administrator to Admin → Tickets, which opens it.
  const { pendingAdminTicket } = useTickets()
  useEffect(() => {
    if (pendingAdminTicket !== null && canOpenAdmin) {
      setAdminTab('tickets')
      setView('admin')
    }
  }, [pendingAdminTicket, canOpenAdmin])

  return (
    <AppShell title={meta.title} subtitle={meta.subtitle} activeView={view} onNavigate={navigate} onToggleDocs={toggleDocs}>
      <div className={viewClass('dashboard', view)}>
        <HomePage onNavigate={navigate} active={view === 'dashboard'} onModuleChange={setHomeModule} />
      </div>
      <div className={viewClass('h2h', view)}>
        <H2HTrackingPage />
      </div>
      <div className={viewClass('mlos-qc', view)}>
        <MlosQcPage />
      </div>
      <div className={viewClass('mlos-duplicate-checker', view)}>
        <DuplicateCheckerPage />
      </div>
      <div className={viewClass('mlos-coordinate-review', view)}>
        <CoordinateReviewPage />
      </div>
      <div className={viewClass('mlos-ops', view)}>
        <MlosOpsPage />
      </div>
      <div className={viewClass('mlos-admin-standardize', view)}>
        <AdminStandardizePage />
      </div>
      <div className={viewClass('uuid-checker', view)}>
        <UuidCheckerPage />
      </div>
      <div className={viewClass('uuid-generator', view)}>
        <UuidGeneratorPage />
      </div>
      <div className={viewClass('reach', view)}>
        <ReachAnalysisPage />
      </div>
      <div className={viewClass('device-tracking', view)}>
        <DeviceTrackingPage />
      </div>
      <div className={viewClass('contact-analysis', view)}>
        <ContactAnalysisPage />
      </div>
      <div className={viewClass('target-area', view)}>
        <TargetAreaPage />
      </div>
      <div className={viewClass('target-area-buffer', view)}>
        <TargetAreaBufferPage />
      </div>
      <div className={viewClass('campaign-checkout', view)}>
        <CheckoutPage />
      </div>
      <div className={viewClass('microplan-combine', view)}>
        <MicroplanCombinePage />
      </div>
      <div className={viewClass('microplan-daily-plan', view)}>
        <DailyPlanPage />
      </div>
      <div className={viewClass('microplan-standardize', view)}>
        <DipStandardizePage />
      </div>
      <div className={viewClass('microplan-validate', view)}>
        <ValidateDipPage />
      </div>
      <div className={viewClass('microplan-merger', view)}>
        <DipMergerPage />
      </div>
      <div className={viewClass('microplan-generator', view)}>
        <DipGeneratorPage onNavigate={navigate} />
      </div>
      <div className={viewClass('compiler-tracks', view)}>
        <TracksPage />
      </div>
      <div className={viewClass('compiler-disaggregate', view)}>
        <DisaggregatePage />
      </div>
      <div className={viewClass('compiler-lga-data', view)}>
        <LgaDataPage />
      </div>
      <div className={viewClass('daily-report', view)}>
        <DailyReportPage />
      </div>
      <div className={viewClass('post-implementation', view)}>
        <PostImplementationPage />
      </div>
      <div className={viewClass('admin', view)}>
        <AdminPage tab={adminTab} onTabChange={setAdminTab} onNavigate={navigate} active={view === 'admin'} />
      </div>
      <div className={viewClass('docs', view)}>
        <DocsPage
          scope={docsScope}
          active={view === 'docs'}
          onScopeChange={setDocsScope}
          onBack={closeDocs}
          onOpenTool={navigate}
        />
      </div>
    </AppShell>
  )
}

// Tickets (the Report a problem dialog, My tickets) are available on every page, so their provider wraps the app.
export default function App() {
  return (
    <TicketsProvider>
      <AppContent />
    </TicketsProvider>
  )
}
