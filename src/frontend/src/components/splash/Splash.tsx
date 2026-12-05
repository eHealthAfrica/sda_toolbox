import { useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { APP_VERSION } from '../../appVersion'
import { runStartupChecks } from './startupChecks'
import type { Problem, Row, RowKey, RowState } from './startupChecks'
import { WHATS_NEW } from './whatsNew'
import type { NewsItem } from './whatsNew'
import './Splash.css'

// The start-up screen: a real health check (server, settlements database, job history) behind the brand,
// shown once per browser session. It never makes anyone click to get in: when everything is fine it opens
// the app by itself, and a click or key skips it. It stops only to tell the truth about a problem, or to
// show "What's new" the first time after an update. Its first frame is also in index.html, so there is no
// blank page while this bundle loads; keep the two in step (same class names, same layout).

const SEEN_KEY = 'sda-splash-seen'
const VERSION_KEY = 'sda-toolbox-last-version'
/** The brand stays up at least this long, so a very fast start is not a flash. */
const MIN_SHOW_MS = 800
const READY_HOLD_MS = 350
const FADE_MS = 420

const SLOW_MESSAGE = 'The settlements database is answering slowly today. Tools that read it may take longer than usual.'
const PROBLEM_TOAST: Record<Problem, (note: string) => string> = {
  server: () => 'The Toolbox server is not answering. Tools will fail until it is back.',
  database: () => 'The settlements database is not reachable. Tools that read settlement boundaries and grids will fail until it is back.',
  critical: (note) => `The server reports a problem (${note}). Some tools may fail.`,
}

// Read once, when this file loads (not per render): React's StrictMode runs component code twice in
// development, and the second run must not see what the first one stored.
const boot = (() => {
  let skip = false
  let news: NewsItem[] | null = null
  let from: string | null = null
  try {
    skip = sessionStorage.getItem(SEEN_KEY) === '1'
  } catch {
    /* storage can be blocked; then the screen simply shows every time */
  }
  try {
    const last = localStorage.getItem(VERSION_KEY)
    localStorage.setItem(VERSION_KEY, APP_VERSION)
    if (last && last !== APP_VERSION && WHATS_NEW[APP_VERSION]) {
      news = WHATS_NEW[APP_VERSION]
      from = last
    }
  } catch {
    /* as above */
  }
  return { skip, news, from }
})()

type Phase = 'checking' | 'ready' | 'problem' | 'news' | 'leaving' | 'gone'

const INITIAL_ROWS: Record<RowKey, Row> = {
  server: { state: 'run', detail: '' },
  database: { state: 'run', detail: '' },
  jobs: { state: 'run', detail: '' },
}
const ROW_LABELS: Record<RowKey, string> = { server: 'Server', database: 'Settlements database', jobs: 'Job history' }

function delay(ms: number) {
  return new Promise<void>((resolve) => setTimeout(resolve, ms))
}

function RowIcon({ state }: { state: RowState }): ReactNode {
  if (state === 'run') return <span className="sp-spn" />
  if (state === 'ok') {
    return (
      <svg width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true">
        <circle cx="8" cy="8" r="7" fill="#0ca30c" />
        <path d="M4.8 8.2l2.2 2.2 4.2-4.4" stroke="#fff" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
    )
  }
  if (state === 'slow') {
    return (
      <svg width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true">
        <circle cx="8" cy="8" r="7" fill="#fab219" />
        <path d="M8 4.4V8l2.3 1.5" stroke="#3d2a00" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
    )
  }
  if (state === 'fail') {
    return (
      <svg width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true">
        <circle cx="8" cy="8" r="7" fill="#d03b3b" />
        <path d="M5.4 5.4l5.2 5.2M10.6 5.4l-5.2 5.2" stroke="#fff" strokeWidth="1.7" strokeLinecap="round" />
      </svg>
    )
  }
  return <span className="sp-dot" />
}

export default function Splash() {
  const [phase, setPhase] = useState<Phase>(boot.skip ? 'gone' : 'checking')
  const [rows, setRows] = useState<Record<RowKey, Row>>(INITIAL_ROWS)
  const [problem, setProblem] = useState<Problem | null>(null)
  const [note, setNote] = useState('')
  const [attempt, setAttempt] = useState(0)
  const [toast, setToast] = useState<string | null>(null)
  // Set when the person skipped the screen: whatever the checks find afterwards is shown as a toast instead.
  const skipped = useRef(false)
  const lateWarning = useRef<string | null>(null)
  const firstAction = useRef<HTMLButtonElement>(null)

  function leave() {
    setPhase('leaving')
    try {
      sessionStorage.setItem(SEEN_KEY, '1')
    } catch {
      /* ignore */
    }
    setTimeout(() => {
      setPhase('gone')
      if (lateWarning.current) {
        setToast(lateWarning.current)
        lateWarning.current = null
      }
    }, FADE_MS)
  }

  useEffect(() => {
    if (boot.skip) return
    const controller = new AbortController()
    setRows(INITIAL_ROWS)
    setProblem(null)
    setPhase('checking')
    const minimum = delay(attempt === 0 ? MIN_SHOW_MS : 0)

    void (async () => {
      const result = await runStartupChecks(
        (key, row) => {
          if (!controller.signal.aborted) setRows((previous) => ({ ...previous, [key]: row }))
        },
        controller.signal,
      )
      if (!result || controller.signal.aborted) return
      // The person skipped the screen: never hide a problem because of it, say it in a toast instead.
      const tellLate = () => {
        if (result.problem) setToast(PROBLEM_TOAST[result.problem](result.note))
        else if (result.slow) setToast(SLOW_MESSAGE)
      }
      if (skipped.current) return tellLate()
      await minimum
      if (controller.signal.aborted) return
      if (skipped.current) return tellLate()
      if (result.problem) {
        setProblem(result.problem)
        setNote(result.note)
        setPhase('problem')
        return
      }
      if (result.slow) lateWarning.current = SLOW_MESSAGE
      setPhase('ready')
      await delay(READY_HOLD_MS)
      if (controller.signal.aborted || skipped.current) return
      if (boot.news) setPhase('news')
      else leave()
    })()

    return () => controller.abort()
    // leave() only uses refs and setters, so it is safe to leave out.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [attempt])

  // Click anywhere, or Enter / Space / Escape, skips the screen while it is just checking.
  const canSkip = phase === 'checking' || phase === 'ready'
  function skip() {
    if (!canSkip) return
    skipped.current = true
    leave()
  }
  useEffect(() => {
    if (!canSkip) return
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape' || event.key === 'Enter' || event.key === ' ') {
        event.preventDefault()
        skip()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [canSkip])

  useEffect(() => {
    if (phase === 'problem' || phase === 'news') firstAction.current?.focus()
  }, [phase])

  // The toast goes away by itself.
  useEffect(() => {
    if (!toast) return
    const timer = setTimeout(() => setToast(null), 9000)
    return () => clearTimeout(timer)
  }, [toast])

  const toastNode = toast ? (
    <div className="sp-toast" role="status">
      {toast}
      <button type="button" onClick={() => setToast(null)}>
        Dismiss
      </button>
    </div>
  ) : null

  if (phase === 'gone') return toastNode

  const serverDown = problem === 'server'
  const mood = phase === 'problem' ? (serverDown ? 'bad' : 'warn') : phase === 'checking' || phase === 'ready' ? 'loading' : ''
  let head = 'Starting up'
  let sub = 'Checking that everything the tools need is working'
  if (phase === 'ready' || phase === 'leaving') {
    head = 'Ready'
    sub = 'Opening the Toolbox'
  } else if (phase === 'news') {
    head = `Updated to version ${APP_VERSION}`
    sub = `Here is what changed since ${boot.from}`
  } else if (phase === 'problem') {
    if (problem === 'server') {
      head = 'The Toolbox server is not answering'
      sub = attempt ? `Still no answer after ${attempt + 1} tries` : 'Nothing you did caused this'
    } else if (problem === 'database') {
      head = 'The settlements database is not reachable'
      sub = attempt ? `Still not reachable after ${attempt + 1} tries` : 'The Toolbox is running, but one thing it depends on is not'
    } else {
      head = 'The Toolbox server reports a problem'
      sub = 'It is running, but something it needs is not working'
    }
  }
  const done = Object.values(rows).filter((row) => row.state !== 'run').length
  const progress = phase === 'news' || phase === 'ready' || phase === 'leaving' ? 100 : Math.round((done / 3) * 100)

  return (
    <>
      <div
        className={`sp ${mood}${phase === 'leaving' ? ' out' : ''}`}
        role="dialog"
        aria-modal="true"
        aria-labelledby="sp-head"
        onClick={(event) => {
          if (!(event.target as HTMLElement).closest('button')) skip()
        }}
      >
        <div className="sp-inner">
          <div className="sp-mark">
            <svg viewBox="0 0 24 24" fill="none" stroke="#fff" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <rect x="3" y="9.5" width="18" height="11" rx="2.5" />
              <path d="M9 9.5V7.2a1.7 1.7 0 0 1 1.7-1.7h2.6A1.7 1.7 0 0 1 15 7.2v2.3" />
              <path d="M3 14.5h18" />
              <circle cx="12" cy="14.5" r="1.6" fill="#fff" stroke="none" />
            </svg>
          </div>
          <h1 className="sp-name">SDA Toolbox</h1>
          <p className="sp-tag">Routine data tasks for State Data Analysts</p>
          <div className="sp-head" id="sp-head" aria-live="polite">{head}</div>
          <p className="sp-sub">{sub}</p>
          <div className="sp-bar" aria-hidden="true">
            <i style={{ width: `${progress}%` }} />
          </div>
          <ul className="sp-rows">
            {(Object.keys(ROW_LABELS) as RowKey[]).map((key) => (
              <li key={key} className="sp-row" data-state={rows[key].state}>
                <span className="sp-ic"><RowIcon state={rows[key].state} /></span>
                <span>{ROW_LABELS[key]}</span>
                <span className="sp-st">{rows[key].detail}</span>
              </li>
            ))}
          </ul>

          {phase === 'problem' && serverDown && (
            <div className="sp-msg bad">
              <b>Your work is not lost.</b>
              Check your internet connection, then try again. If it keeps failing, tell the support team on Slack so they can look at the server.
            </div>
          )}
          {phase === 'problem' && problem === 'database' && (
            <div className="sp-msg warn">
              <b>You can still continue.</b>
              Tools that read settlement boundaries and grids will fail until the database is back. The Documentation and the Admin page still work.
            </div>
          )}
          {phase === 'problem' && problem === 'critical' && (
            <div className="sp-msg warn">
              <b>You can still continue.</b>
              {note}. Some tools may fail until this is fixed; the Admin page shows the details.
            </div>
          )}
          {phase === 'news' && boot.news && (
            <div className="sp-news">
              <h2>What&rsquo;s new</h2>
              <ul>
                {boot.news.map((item) => (
                  <li key={item.title}>
                    <b>{item.title}</b>
                    {item.body}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {phase === 'problem' && (
            <div className="sp-actions">
              {serverDown ? (
                <button type="button" ref={firstAction} className="sp-btn sp-btn--primary" onClick={() => setAttempt((n) => n + 1)}>
                  Retry
                </button>
              ) : (
                <>
                  <button type="button" ref={firstAction} className="sp-btn sp-btn--primary" onClick={leave}>
                    Continue anyway
                  </button>
                  <button type="button" className="sp-btn" onClick={() => setAttempt((n) => n + 1)}>
                    Retry
                  </button>
                </>
              )}
            </div>
          )}
          {phase === 'news' && (
            <div className="sp-actions">
              <button type="button" ref={firstAction} className="sp-btn sp-btn--primary" onClick={leave}>
                Got it
              </button>
            </div>
          )}
          {canSkip && <div className="sp-skip">Click anywhere to skip</div>}
        </div>

        {/* In the page flow, below the content (never positioned over it), so it cannot cover a button. */}
        <div className="sp-foot">
          <img src="/eha-logo.png" alt="eHealth Africa" />
          <span>Version {APP_VERSION}</span>
        </div>
      </div>
      {toastNode}
    </>
  )
}
