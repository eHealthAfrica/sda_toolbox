import { useEffect, useState } from 'react'
import type { CSSProperties } from 'react'
import type { AppView } from '../layout/AppShell'
import { fetchJobsSummary, fetchRecentJobs } from '../../api/client'
import type { JobRow, JobsSummary } from '../../types/jobs'
import ReliabilityCard from './ReliabilityCard'

// Every AppView the Dashboard can actually navigate to. Used to guard
// clicking a job row: toolbox/job_tracker/middleware.py logs a few tool keys
// with no frontend page yet ('hitnrun', 'contact-analysis',
// 'submission-reviewer', 'post-implementation-report',
// 'timespent') — a row for one of those stays inert rather
// than calling onNavigate with a view AppShell doesn't know.
const KNOWN_VIEWS = new Set<string>([
  'h2h',
  'mlos-qc',
  'mlos-ops',
  'mlos-admin-standardize',
  'uuid-checker',
  'uuid-generator',
  'reach',
  'target-area',
  'microplan-combine',
  'microplan-daily-plan',
  'microplan-standardize',
  'microplan-validate',
  'microplan-merger',
  'microplan-generator',
  'compiler-tracks',
  'compiler-disaggregate',
  'compiler-lga-data',
  'daily-report',
])

// Job tool keys (middleware.py) whose page is named differently.
const TOOL_VIEW_ALIASES: Record<string, AppView> = {
  update_checkout: 'campaign-checkout',
  'microplan-dip': 'microplan-daily-plan',
}

function formatDuration(ms: number | null): string {
  if (ms === null) return '—'
  if (ms < 1000) return `${ms}ms`
  return `${(ms / 1000).toFixed(1)}s`
}

interface DashboardPageProps {
  onNavigate: (view: AppView) => void
  // Opens Admin → Reliability. Passed in because the tab state lives in App.tsx.
  onOpenReliability: () => void
  // App.tsx keeps every page mounted, so the job log is polled only while this tab is on screen.
  active: boolean
}

const jobThStyle: CSSProperties = {
  textAlign: 'left',
  fontSize: 10.5,
  textTransform: 'uppercase',
  letterSpacing: '0.03em',
  color: 'var(--color-text-muted)',
  fontWeight: 600,
  padding: '6px 8px',
  borderBottom: '1px solid var(--color-border)',
}
const jobTdStyle: CSSProperties = {
  padding: '7px 8px',
  borderBottom: '1px solid var(--color-border)',
  fontSize: 12,
}

const VIEW_LABELS: Partial<Record<AppView, string>> = {
  h2h: 'H2H Settlement Tracking',
  'mlos-qc': 'MLoS · QC & Validation',
  'mlos-ops': 'MLoS · Standardize / Fixer / Update',
  'mlos-admin-standardize': 'MLoS · Standardize Admin Names',
  'uuid-checker': 'UUID Checker',
  'uuid-generator': 'UUID Generator',
  reach: 'REACH Analysis',
  'target-area': 'Target Area Generator',
  'microplan-combine': 'Microplan · Combine DMP Files',
  'microplan-daily-plan': 'Microplan · Expand Daily Plan',
  'microplan-standardize': 'Microplan · Standardize DIP',
  'microplan-validate': 'Microplan · Validate DIP',
  'microplan-merger': 'Microplan · DIP + Map Merger',
  'microplan-generator': 'Microplan · DIP Generator',
  'compiler-tracks': 'Compiler · Tracks',
  'compiler-disaggregate': 'Compiler · Disaggregate MLoS',
  'compiler-lga-data': 'Compiler · Combine LGA Data',
  'daily-report': 'Reporting · Daily Report',
  'campaign-checkout': 'Campaign · Checkout Update',
}

/**
 * Admin → Dashboard: the Job activity card and the reliability summary. This used to be the app's front
 * page; Home (HomePage.tsx) now launches modules, and these two cards moved here because they are for the
 * people who run the Toolbox rather than the analysts who use it.
 *
 * Job activity is backed by a real backend job log (GET /jobs/summary + GET /jobs — toolbox/job_tracker/):
 * every real tool endpoint is logged automatically by JobLoggingMiddleware, so Active/Completed/Failed
 * here are durable, server-side counts across every user of this instance, not a per-tab tally that
 * resets on refresh.
 *
 * The mockup's other dashboard sections (settlement/QC/coverage tiles, coverage map, visitation charts)
 * were sample data standing in for analytics that do not exist in the backend, so they stay out until
 * there is an endpoint behind them — same posture as every other page in this app.
 */
export default function DashboardPage({ onNavigate, onOpenReliability, active }: DashboardPageProps) {
  const [summary, setSummary] = useState<JobsSummary | null>(null)
  const [recentJobs, setRecentJobs] = useState<JobRow[]>([])
  const [loading, setLoading] = useState(true)
  const [fetchError, setFetchError] = useState(false)

  // Poll GET /jobs/summary + GET /jobs on an interval while this tab is on
  // screen, so counts started by another tab/user of this instance show up
  // here too — not just what this render happened to catch on mount. 15s is
  // frequent enough to feel live without hammering the backend for a card
  // that's read far more often than it's written.
  useEffect(() => {
    if (!active) return
    let cancelled = false

    async function load() {
      try {
        const [summaryResult, recentResult] = await Promise.all([fetchJobsSummary(), fetchRecentJobs(8)])
        if (cancelled) return
        setSummary(summaryResult)
        setRecentJobs(recentResult)
        setFetchError(false)
      } catch {
        if (cancelled) return
        setFetchError(true)
      } finally {
        if (!cancelled) setLoading(false)
      }
    }

    load()
    const interval = setInterval(load, 15000)
    return () => {
      cancelled = true
      clearInterval(interval)
    }
  }, [active])

  const activeCount = summary?.active ?? 0
  const completedCount = summary?.completed ?? 0
  const failedCount = summary?.failed ?? 0

  return (
    <div>
      <div className="card" style={{ marginBottom: 16 }}>
        <div className="card-title">Job activity</div>
        <div className="card-sub">
          Across every user of this instance
          {fetchError ? (summary ? ' — couldn’t refresh just now, showing the last counts received' : ' — couldn’t reach the job log') : ''}
        </div>
        <div className="grid grid-g3">
          <div className="stat-tile" style={{ borderLeft: '3px solid var(--color-primary)' }}>
            <div className="stat-label">Active</div>
            <div className="stat-value tabular">{activeCount}</div>
            <div className="stat-foot">still waiting on a response</div>
          </div>
          <div className="stat-tile" style={{ borderLeft: '3px solid var(--color-good)' }}>
            <div className="stat-label">Completed</div>
            <div className="stat-value tabular">{completedCount}</div>
            <div className="stat-foot">came back with a result</div>
          </div>
          <div className="stat-tile" style={{ borderLeft: '3px solid var(--color-critical)' }}>
            <div className="stat-label">Failed</div>
            <div className="stat-value tabular">{failedCount}</div>
            <div className="stat-foot">the request errored or the route crashed</div>
          </div>
        </div>
        {loading ? (
          <div style={{ fontSize: 12, color: 'var(--color-text-muted)', padding: '14px 0 2px' }}>
            Loading recent activity…
          </div>
        ) : recentJobs.length > 0 ? (
          <table style={{ width: '100%', borderCollapse: 'collapse', marginTop: 14, fontSize: 12 }}>
            <thead>
              <tr>
                <th style={jobThStyle}>Tool</th>
                <th style={jobThStyle}>Status</th>
                <th style={jobThStyle}>Started</th>
                <th style={jobThStyle}>Duration</th>
              </tr>
            </thead>
            <tbody>
              {recentJobs.map((job) => {
                const view = TOOL_VIEW_ALIASES[job.tool] ?? (KNOWN_VIEWS.has(job.tool) ? (job.tool as AppView) : null)
                return (
                  <tr
                    key={job.id}
                    onClick={view ? () => onNavigate(view) : undefined}
                    style={{ cursor: view ? 'pointer' : 'default' }}
                  >
                    <td style={jobTdStyle}>{VIEW_LABELS[job.tool as AppView] ?? job.label}</td>
                    <td style={jobTdStyle}>
                      <span className={`job-status-pill job-status-pill--${job.status}`}>{job.status}</span>
                    </td>
                    <td style={jobTdStyle}>{new Date(job.started_at).toLocaleTimeString()}</td>
                    <td style={jobTdStyle}>{formatDuration(job.duration_ms)}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        ) : (
          <div style={{ fontSize: 12, color: 'var(--color-text-muted)', padding: '14px 0 2px' }}>
            {fetchError
              ? "Job activity is temporarily unavailable — couldn't reach the job log."
              : "No submissions yet — run any tool and it'll show up here."}
          </div>
        )}
      </div>

      <ReliabilityCard onOpen={onOpenReliability} />
    </div>
  )
}
