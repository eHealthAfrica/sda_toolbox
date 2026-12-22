// What the idle sign-out needs to know, kept apart from React and from the API client so both can use it.
//
// Two things are tracked. First, whether anything is running right now (requests in flight). Second, when the
// person last did something. The second is mirrored into localStorage so that several tabs agree: working in
// one tab keeps the others signed in, and a tab that comes back after a lock screen or a night's sleep can tell
// how long the person has really been away.
//
// Every storage access is wrapped, because some locked-down browser profiles throw on it. Without storage the
// idle clock still works inside one tab.

export const ACTIVITY_KEY = 'toolbox.activity'
export const RUNNING_KEY = 'toolbox.running'

function parseMinutes(raw: unknown): number {
  if (raw === undefined || raw === null || String(raw).trim() === '') return 30
  const text = String(raw).trim().toLowerCase()
  if (text === 'off' || text === 'false') return 0
  const minutes = Number(text)
  return Number.isFinite(minutes) && minutes >= 0 ? minutes : 30
}

// Minutes of no activity before the person is signed out. 0 turns the idle sign-out off. Set at build time
// (VITE_IDLE_MINUTES, FRONTEND_IDLE_MINUTES in the root .env); 30 when not set.
export const IDLE_MINUTES: number = parseMinutes(import.meta.env.VITE_IDLE_MINUTES)
export const IDLE_LIMIT_MS: number = Math.round(IDLE_MINUTES * 60_000)
// How long before the sign-out the person is warned. Never more than a third of the limit.
export const IDLE_WARNING_MS: number = Math.min(60_000, Math.floor(IDLE_LIMIT_MS / 3))

export function idleNotice(): string {
  const minutes = Number.isInteger(IDLE_MINUTES) ? String(IDLE_MINUTES) : IDLE_MINUTES.toFixed(1)
  return `You were signed out after ${minutes} minute${IDLE_MINUTES === 1 ? '' : 's'} of inactivity. Sign in to continue.`
}

// --- Requests in flight --------------------------------------------------------------------------------------

let inFlight = 0

/** Call when a request starts; call the function it returns when the request ends. Safe to call twice. */
export function trackRequest(): () => void {
  inFlight += 1
  let finished = false
  return () => {
    if (finished) return
    finished = true
    inFlight = Math.max(0, inFlight - 1)
  }
}

export function requestsInFlight(): number {
  return inFlight
}

// --- Runs under way ------------------------------------------------------------------------------------------
//
// The job tracker (state/jobTracker.tsx) reports the names of the runs it has marked active here. The idle
// sign-out reads them from this store instead of from React context, because the sign-in gate that mounts it sits
// above the job tracker in the component tree.

let activeRuns: string[] = []
const runListeners = new Set<() => void>()

export function setActiveRuns(labels: string[]): void {
  if (labels.length === activeRuns.length && labels.every((label, index) => label === activeRuns[index])) return
  activeRuns = labels
  runListeners.forEach((listener) => listener())
}

/** The same array object until the set of runs changes, as useSyncExternalStore needs. */
export function getActiveRuns(): string[] {
  return activeRuns
}

export function subscribeActiveRuns(listener: () => void): () => void {
  runListeners.add(listener)
  return () => {
    runListeners.delete(listener)
  }
}

// --- Last activity -------------------------------------------------------------------------------------------

const WRITE_EVERY_MS = 5_000
let lastLocal = 0
let lastWritten = 0

function readStored(): number {
  try {
    return Number(localStorage.getItem(ACTIVITY_KEY)) || 0
  } catch {
    return 0
  }
}

/** Record that the person (or a running process) is active now. The storage write is throttled unless forced. */
export function markActivity(now: number = Date.now(), force = false): void {
  lastLocal = now
  if (!force && now - lastWritten < WRITE_EVERY_MS) return
  lastWritten = now
  try {
    localStorage.setItem(ACTIVITY_KEY, String(now))
  } catch {
    // Best effort, see above.
  }
}

/** The latest activity seen by this tab or any other tab of this app. 0 when there has been none. */
export function lastActivityAt(): number {
  return Math.max(lastLocal, readStored())
}

/**
 * True when a stored session is older than the idle limit: the last activity anywhere was longer ago than
 * the limit. Used once at start-up, so a session left behind overnight, or by a browser that was closed, is
 * not picked up again. A first run with nothing stored counts as fresh.
 */
export function activityIsStale(limitMs: number, now: number = Date.now()): boolean {
  if (limitMs <= 0) return false
  const stored = readStored()
  return stored > 0 && now - stored > limitMs
}

// --- Runs interrupted by a reload ----------------------------------------------------------------------------
//
// The browser can reload or discard a tab that has been in the background, which drops a request that was in
// flight. sessionStorage survives that reload (it belongs to the tab), so the names of the runs under way are
// written there while they run. After a reload they are read back once, so the person is told which run was
// cut off instead of finding an empty page.

export function writeRunning(labels: string[]): void {
  try {
    if (labels.length) sessionStorage.setItem(RUNNING_KEY, JSON.stringify(labels.slice(0, 5)))
    else sessionStorage.removeItem(RUNNING_KEY)
  } catch {
    // Best effort.
  }
}

export function takeInterruptedRuns(): string[] {
  try {
    const raw = sessionStorage.getItem(RUNNING_KEY)
    sessionStorage.removeItem(RUNNING_KEY)
    if (!raw) return []
    const parsed: unknown = JSON.parse(raw)
    return Array.isArray(parsed) ? parsed.filter((item): item is string => typeof item === 'string').slice(0, 5) : []
  } catch {
    return []
  }
}
