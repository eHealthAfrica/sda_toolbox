// Mirrors toolbox/job_tracker/store.py's `jobs` table / get_summary() /
// get_recent() — the backend-persisted replacement for the old
// state/jobTracker.tsx session-only tracker. Every real tool endpoint is
// logged automatically by JobLoggingMiddleware (toolbox/job_tracker/
// middleware.py), so these counts survive a page reload and are shared
// across every user hitting this backend instance, unlike the old
// React-only tracker they replace.
export type JobStatus = 'active' | 'completed' | 'failed'

export interface JobsSummary {
  active: number
  completed: number
  failed: number
  total: number
}

// One row from GET /jobs. `tool` is the same short key
// state/jobTracker.tsx's AppView union uses (see middleware.py's
// TOOL_ENDPOINTS table) — but not every tool key currently has a frontend
// page (e.g. 'hitnrun', 'contact-analysis'), so treat it as a plain string,
// not AppView, and guard before navigating on it. `label` is a static
// human-readable tool name (e.g. "Tracking — Gridded H2H"), not a per-run
// identifier — the backend doesn't record the uploaded filename the old
// client-side tracker used to show under "Run".
export interface JobRow {
  id: string
  tool: string
  label: string
  method: string
  path: string
  status: JobStatus
  status_code: number | null
  started_at: string
  ended_at: string | null
  duration_ms: number | null
  error: string | null
  // Added by the reliability work (see "SDA Toolbox Reliability: Backend
  // Spec"). Optional because a backend that has not been upgraded yet does
  // not send them; everything that reads them must cope with undefined.
  // The signed-in user who ran it (their user name); empty for the canary and for runs from before sign-in existed.
  username?: string | null
  error_category?: string | null
  error_type?: string | null
  error_detail?: string | null
  traceback_hash?: string | null
  stage?: string | null
  source?: 'user' | 'canary'
  input_bytes?: number | null
  // What the data checks found, as "<code>: <message>; <code>: <message>" (the X-Data-Warning header kept on the
  // job). Null or absent when the run had no findings. See utils/dataWarnings.ts.
  data_warning?: string | null
}

// One limit the data checks use, from GET /dataops/thresholds. `kind` says what the number measures: a share
// of rows (0 to 1), a ratio between two runs' sizes, or a plain count.
export interface DataThreshold {
  name: string
  kind: 'share' | 'ratio' | 'count'
  default: number
  value: number
  meaning: string
}
