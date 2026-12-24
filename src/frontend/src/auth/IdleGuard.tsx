import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from 'react'
import {
  getActiveRuns,
  IDLE_LIMIT_MS,
  IDLE_WARNING_MS,
  lastActivityAt,
  markActivity,
  requestsInFlight,
  subscribeActiveRuns,
  takeInterruptedRuns,
  writeRunning,
} from '../api/activity'
import { useAuth } from './AuthContext'

// Read once per page load, before anything can start a run: the runs a previous page in this tab was doing when
// the browser reloaded it. Empty after a normal sign-in.
const INTERRUPTED_AT_LOAD = takeInterruptedRuns()

// Input that counts as the person being there. A mouse move counts, a timer or a finished download does not.
// 'scroll' is left out on purpose: focusing a button or a page that re-lays itself out fires it without anyone
// touching anything. Real scrolling arrives as 'wheel', 'touchstart', a key press or a click on the scrollbar.
const ACTIVITY_EVENTS = ['pointerdown', 'pointermove', 'keydown', 'wheel', 'touchstart'] as const

/**
 * Signs the person out after a stretch of inactivity, and never while something is running.
 *
 * "Running" is any run the job tracker has marked active, or any request still in flight. While either holds, the
 * clock does not advance (it is stamped as activity), so a long run, a minimised window or a locked screen cannot
 * end the session underneath it. When the run finishes, the full idle time starts again, so the person has a
 * whole interval to come back and collect the result.
 *
 * The check is a clock comparison, not a countdown, so it stays right when the browser slows a background tab's
 * timers, and it runs again the moment the tab is visible. Activity is shared between tabs through localStorage.
 * Also tells the person which run was cut off when the browser reloaded the tab mid-run.
 */
export default function IdleGuard() {
  const { signOutIdle } = useAuth()
  // Read through a ref so the checks below keep one identity however the auth context re-renders.
  const signOutRef = useRef(signOutIdle)
  signOutRef.current = signOutIdle
  const [secondsLeft, setSecondsLeft] = useState<number | null>(null)
  const [interrupted, setInterrupted] = useState<string[]>(INTERRUPTED_AT_LOAD)

  // The runs the job tracker has marked active (it reports them to api/activity.ts).
  const activeLabels = useSyncExternalStore(subscribeActiveRuns, getActiveRuns)
  const activeRef = useRef(activeLabels.length > 0)
  activeRef.current = activeLabels.length > 0
  const warningShown = useRef(false)
  const signingOut = useRef(false)
  const enabled = IDLE_LIMIT_MS > 0

  const busy = useCallback(() => activeRef.current || requestsInFlight() > 0, [])

  const check = useCallback(() => {
    if (!enabled || signingOut.current) return
    const now = Date.now()
    if (busy()) {
      markActivity(now)
      if (warningShown.current) {
        warningShown.current = false
        setSecondsLeft(null)
      }
      return
    }
    const idle = now - lastActivityAt()
    if (idle >= IDLE_LIMIT_MS) {
      signingOut.current = true
      void signOutRef.current()
      return
    }
    const left = IDLE_LIMIT_MS - idle
    if (left <= IDLE_WARNING_MS) {
      warningShown.current = true
      setSecondsLeft(Math.max(1, Math.ceil(left / 1000)))
    } else if (warningShown.current) {
      warningShown.current = false
      setSecondsLeft(null)
    }
  }, [busy, enabled])

  // The clock: once a second, and straight away when the tab is shown again, the window is focused, the page
  // comes back from the browser's cache, or the network returns.
  useEffect(() => {
    if (enabled) markActivity(Date.now(), true)
  }, [enabled])

  useEffect(() => {
    if (!enabled) return
    const timer = window.setInterval(check, 1000)
    const onShown = () => {
      if (document.visibilityState !== 'hidden') check()
    }
    document.addEventListener('visibilitychange', onShown)
    window.addEventListener('focus', onShown)
    window.addEventListener('pageshow', onShown)
    window.addEventListener('online', onShown)
    return () => {
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', onShown)
      window.removeEventListener('focus', onShown)
      window.removeEventListener('pageshow', onShown)
      window.removeEventListener('online', onShown)
    }
  }, [check, enabled])

  // The person's own input. Once the limit has passed with nothing running, input no longer revives the session:
  // someone who walks up to a locked-and-forgotten screen must sign in again.
  useEffect(() => {
    if (!enabled) return
    let lastSeen = 0
    let lastX = -1
    let lastY = -1
    function onInput(event: Event) {
      // A page that moves under a still mouse makes the browser send a pointermove with the same position.
      // Only a pointer that has really moved counts.
      if (event.type === 'pointermove') {
        const { clientX, clientY } = event as PointerEvent
        const moved = Math.abs(clientX - lastX) + Math.abs(clientY - lastY) >= 4
        lastX = clientX
        lastY = clientY
        if (!moved) return
      }
      const now = Date.now()
      if (now - lastSeen < 1000) return
      lastSeen = now
      if (!busy() && now - lastActivityAt() >= IDLE_LIMIT_MS) {
        check()
        return
      }
      markActivity(now)
      if (warningShown.current) {
        warningShown.current = false
        setSecondsLeft(null)
      }
    }
    for (const name of ACTIVITY_EVENTS) window.addEventListener(name, onInput, { passive: true, capture: true })
    return () => {
      for (const name of ACTIVITY_EVENTS) window.removeEventListener(name, onInput, { capture: true })
    }
  }, [busy, check, enabled])

  // A run that has just finished starts a fresh idle interval, so its result is still there when the person
  // comes back. Runs under way are also written to sessionStorage, for the reload notice above.
  const activeKey = activeLabels.join('\u0001')
  const wasActive = useRef(false)
  useEffect(() => {
    writeRunning(activeKey ? activeKey.split('\u0001') : [])
    if (wasActive.current && !activeKey) markActivity(Date.now(), true)
    wasActive.current = activeKey !== ''
  }, [activeKey])
  useEffect(() => () => writeRunning([]), [])

  function stay() {
    markActivity(Date.now(), true)
    warningShown.current = false
    setSecondsLeft(null)
  }

  return (
    <>
      {interrupted.length > 0 && (
        <div className="idle-notice" role="status">
          <div>
            <strong>This page was reloaded while {interrupted.length === 1 ? 'a run was' : 'runs were'} under way.</strong>{' '}
            {interrupted.join(', ')} may have finished on the server, but the result can no longer be shown here. Run it
            again if you need the file. If your browser keeps reloading this tab, set it to keep this site active (Chrome:
            Memory Saver; Edge: Sleeping tabs).
          </div>
          <button type="button" className="idle-notice__close" onClick={() => setInterrupted([])} aria-label="Dismiss">
            Dismiss
          </button>
        </div>
      )}
      {secondsLeft !== null && (
        <div className="idle-overlay" role="alertdialog" aria-modal="true" aria-labelledby="idle-title" aria-describedby="idle-body">
          <div className="idle-dialog">
            <h2 id="idle-title" className="idle-dialog__title">Still there?</h2>
            <p id="idle-body" className="idle-dialog__body">
              You will be signed out in <strong>{secondsLeft}</strong> second{secondsLeft === 1 ? '' : 's'} because the Toolbox
              has been idle. Results shown on screen are cleared when you are signed out. Nothing is running now.
            </p>
            <button type="button" className="auth-submit" onClick={stay} autoFocus>
              Stay signed in
            </button>
          </div>
        </div>
      )}
    </>
  )
}
