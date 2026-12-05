import { fetchHealth, fetchReady } from '../../api/client'
import type { ReadyReport } from '../../types/reliability'

// What the start-up screen asks the backend, and how it reads the answers.
//
//   Server              GET /health  (the process is up)
//   Settlements database  the 'postgis' check in GET /ready
//   Job history         the 'jobs_db' check in GET /ready
//
// A failing 'postgis' check is only a warning on the backend (status "degraded"), so the screen lets the
// person continue. A failing critical check (job history, disk space, ...) means tools will fail, which
// the screen says plainly, but it still lets them in: the Admin page is how it gets fixed. If the server
// does not answer at all there is nothing to continue to, so the screen offers Retry only.

export type RowState = 'run' | 'ok' | 'slow' | 'fail' | 'skip'
export interface Row {
  state: RowState
  detail: string
}
export type RowKey = 'server' | 'database' | 'jobs'
export type Problem = 'server' | 'database' | 'critical'

export interface StartupResult {
  problem: Problem | null
  /** The database answered, but slowly. */
  slow: boolean
  /** For a 'critical' problem: which check failed and why, in the backend's own (password-free) words. */
  note: string
}

export const HEALTH_TIMEOUT_MS = 5000
export const READY_TIMEOUT_MS = 10000
/** A check that takes this long is shown as slow. */
export const SLOW_MS = 2000

export function formatMs(ms: number): string {
  return ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1)} s`
}

/** Turns the /ready report into the two rows below the server row, plus the verdict. Pure, so it is easy to check. */
export function interpretReady(report: ReadyReport): { database: Row; jobs: Row } & StartupResult {
  const find = (name: string) => report.checks.find((check) => check.name === name)
  const postgis = find('postgis')
  const jobsDb = find('jobs_db')

  let database: Row = { state: 'skip', detail: 'Not reported' }
  if (postgis) {
    if (!postgis.ok) database = { state: 'fail', detail: 'Not reachable' }
    else if ((postgis.ms ?? 0) >= SLOW_MS) database = { state: 'slow', detail: formatMs(postgis.ms ?? 0) }
    else database = { state: 'ok', detail: postgis.ms === null ? '' : formatMs(postgis.ms) }
  }

  let jobs: Row = { state: 'skip', detail: 'Not reported' }
  if (jobsDb) {
    jobs = jobsDb.ok
      ? { state: 'ok', detail: jobsDb.ms === null ? '' : formatMs(jobsDb.ms) }
      : { state: 'fail', detail: 'Not readable' }
  }

  const failedCritical = report.checks.filter((check) => check.critical && !check.ok)
  let problem: Problem | null = null
  let note = ''
  if (failedCritical.length > 0) {
    problem = 'critical'
    const first = failedCritical[0]
    note = `${first.name.replace(/_/g, ' ')}${first.detail ? `: ${first.detail}` : ''}`
  } else if (database.state === 'fail') {
    problem = 'database'
  }
  return { database, jobs, problem, slow: database.state === 'slow', note }
}

// A request that gives up after `ms`, or sooner when `outer` aborts.
function timed(ms: number, outer: AbortSignal) {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), ms)
  const onOuter = () => controller.abort()
  outer.addEventListener('abort', onOuter)
  return {
    signal: controller.signal,
    done: () => {
      clearTimeout(timer)
      outer.removeEventListener('abort', onOuter)
    },
  }
}

/**
 * Runs the checks, reporting each row as it settles. Resolves to null when `signal` aborts first.
 * Never rejects: an unreadable /ready (an older backend without it, a timeout) just leaves the two
 * database rows as "Not checked" and lets the person in.
 */
export async function runStartupChecks(
  onRow: (key: RowKey, row: Row) => void,
  signal: AbortSignal,
): Promise<StartupResult | null> {
  const started = performance.now()
  const health = timed(HEALTH_TIMEOUT_MS, signal)
  try {
    await fetchHealth({ signal: health.signal })
    onRow('server', { state: 'ok', detail: formatMs(performance.now() - started) })
  } catch {
    if (signal.aborted) return null
    onRow('server', { state: 'fail', detail: 'No answer' })
    onRow('database', { state: 'skip', detail: 'Not checked' })
    onRow('jobs', { state: 'skip', detail: 'Not checked' })
    return { problem: 'server', slow: false, note: '' }
  } finally {
    health.done()
  }

  const ready = timed(READY_TIMEOUT_MS, signal)
  try {
    const report = await fetchReady({ signal: ready.signal })
    const result = interpretReady(report)
    onRow('database', result.database)
    onRow('jobs', result.jobs)
    return { problem: result.problem, slow: result.slow, note: result.note }
  } catch {
    if (signal.aborted) return null
    onRow('database', { state: 'skip', detail: 'Not checked' })
    onRow('jobs', { state: 'skip', detail: 'Not checked' })
    return { problem: null, slow: false, note: '' }
  } finally {
    ready.done()
  }
}
