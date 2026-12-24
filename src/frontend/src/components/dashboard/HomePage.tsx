import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { useAuth } from '../../auth/AuthContext'
import type { AppView } from '../layout/AppShell'
import { NAV_GROUPS } from '../layout/navConfig'
import type { NavGroupConfig, NavItemConfig } from '../layout/navConfig'
import { useJobTracker } from '../../state/jobTracker'
import { MODULE_DESC, QUICK_TOOLS, TOOL_DESC, findNavItem, moduleIcon } from './homeData'

interface HomePageProps {
  onNavigate: (view: AppView) => void
  // App.tsx keeps every page mounted; the "/" shortcut only listens while Home is on screen.
  active: boolean
  // Tells the app which module is open, so the Documentation icon can show just that module's tools.
  onModuleChange?: (module: string | null) => void
}

const RECENT_RUNS_SHOWN = 3

function toolMatches(tool: NavItemConfig, group: NavGroupConfig, query: string): boolean {
  return `${tool.label} ${TOOL_DESC[tool.view] ?? ''} ${group.label}`.toLowerCase().includes(query)
}

type DayPart = 'morning' | 'afternoon' | 'evening'

// Before noon is morning, before 6 pm is afternoon, and the rest of the day is evening.
function dayPart(now: Date): DayPart {
  const hour = now.getHours()
  return hour < 12 ? 'morning' : hour < 18 ? 'afternoon' : 'evening'
}

// What to call the person: the first word of their display name ("Richard Nwaiwu" -> "Richard").
function firstName(name: string | null | undefined): string {
  return (name ?? '').trim().split(/\s+/)[0] ?? ''
}

function DayIcon({ part }: { part: DayPart }) {
  const common = { width: 21, height: 21, viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', strokeWidth: 1.8, strokeLinecap: 'round' as const, 'aria-hidden': true }
  if (part === 'morning') {
    return (
      <svg {...common}>
        <path d="M5 17a7 7 0 0114 0" />
        <path d="M2 20h20M12 4v3M4.9 8.9l1.7 1.7M19.1 8.9l-1.7 1.7" />
      </svg>
    )
  }
  if (part === 'afternoon') {
    return (
      <svg {...common}>
        <circle cx="12" cy="12" r="4.2" />
        <path d="M12 2.5v2.4M12 19.1v2.4M2.5 12h2.4M19.1 12h2.4M5.3 5.3L7 7M17 17l1.7 1.7M18.7 5.3L17 7M7 17l-1.7 1.7" />
      </svg>
    )
  }
  return (
    <svg {...common} strokeLinejoin="round">
      <path d="M20 14.5A8 8 0 019.5 4a8 8 0 1010.5 10.5z" />
    </svg>
  )
}

function ToolTile({ tool, onOpen }: { tool: NavItemConfig; onOpen: (view: AppView) => void }) {
  return (
    <button type="button" className="tool-tile" onClick={() => onOpen(tool.view)}>
      <div className="tool-tile__row">
        <h3>{tool.label}</h3>
        {tool.badge && <span className="app-sidebar__badge">{tool.badge}</span>}
      </div>
      <p>{TOOL_DESC[tool.view] ?? ''}</p>
      <span className="tool-tile__go">Open →</span>
    </button>
  )
}

interface TipState {
  group: NavGroupConfig
  rect: DOMRect
}

/**
 * Home — the front page. It launches modules (the sidebar's groups) rather than single tools: hovering a
 * module shows what is inside it, clicking opens that module's tools. Search looks across every tool. The
 * job counts and the reliability summary that used to sit here moved to Admin → Dashboard.
 *
 * "Your recent runs" is this browser session's own list (state/jobTracker.tsx), so it is empty until a tool
 * has been run, and then the section appears.
 */
export default function HomePage({ onNavigate, active, onModuleChange }: HomePageProps) {
  const { jobs } = useJobTracker()
  const { user } = useAuth()
  // The greeting follows the clock; checking once a minute is enough to change colour at noon and at 6 pm.
  const [now, setNow] = useState(() => new Date())
  useEffect(() => {
    const timer = window.setInterval(() => setNow(new Date()), 60_000)
    return () => window.clearInterval(timer)
  }, [])
  const part = dayPart(now)
  const who = user ? firstName(user.name || user.username) : ''
  const [query, setQuery] = useState('')
  const [openModule, setOpenModule] = useState<string | null>(null)
  const [tip, setTip] = useState<TipState | null>(null)
  const [tipPos, setTipPos] = useState<{ left: number; top: number } | null>(null)
  const searchRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    onModuleChange?.(openModule)
  }, [openModule, onModuleChange])
  const tipRef = useRef<HTMLDivElement>(null)

  const q = query.trim().toLowerCase()
  const recentRuns = useMemo(
    () =>
      [...jobs]
        .sort((a, b) => (b.endedAt ?? b.startedAt) - (a.endedAt ?? a.startedAt))
        .slice(0, RECENT_RUNS_SHOWN),
    [jobs],
  )

  // "/" focuses the search box, unless the user is already typing somewhere.
  useEffect(() => {
    if (!active) return
    function onKeyDown(event: KeyboardEvent) {
      if (event.key !== '/') return
      const tag = (document.activeElement?.tagName ?? '').toLowerCase()
      if (tag === 'input' || tag === 'textarea' || tag === 'select') return
      event.preventDefault()
      searchRef.current?.focus()
    }
    document.addEventListener('keydown', onKeyDown)
    return () => document.removeEventListener('keydown', onKeyDown)
  }, [active])

  // Place the tooltip under the card (or above it when there is no room), kept inside the window.
  useLayoutEffect(() => {
    if (!tip || !tipRef.current) {
      setTipPos(null)
      return
    }
    const width = tipRef.current.offsetWidth
    const height = tipRef.current.offsetHeight
    const left = Math.min(Math.max(8, tip.rect.left + tip.rect.width / 2 - width / 2), window.innerWidth - width - 8)
    let top = tip.rect.bottom + 8
    if (top + height > window.innerHeight - 8) top = Math.max(8, tip.rect.top - height - 8)
    setTipPos({ left, top })
  }, [tip])

  function showTip(group: NavGroupConfig, element: HTMLElement) {
    setTip({ group, rect: element.getBoundingClientRect() })
  }

  const moduleGroup = openModule ? NAV_GROUPS.find((g) => g.label === openModule) ?? null : null
  const searching = q.length > 0
  const atRoot = !searching && !moduleGroup

  const searchHits = searching
    ? NAV_GROUPS.map((group) => ({ group, tools: group.items.filter((tool) => toolMatches(tool, group, q)) })).filter(
        (hit) => hit.tools.length > 0,
      )
    : []

  return (
    <div>
      <div className={`home-hero home-hero--${part}`}>
        <div className="home-hero__who">
          <div className="home-hero__date">
            {now.toLocaleDateString('en-GB', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' })}
          </div>
          <h2 className="home-hero__hello">
            <DayIcon part={part} />
            Good {part}
            {who ? `, ${who}` : ''}
          </h2>
        </div>
        <label className="home-search" aria-label="Search tools">
          <svg width="14" height="14" viewBox="0 0 16 16" fill="none">
            <circle cx="7" cy="7" r="4.8" stroke="currentColor" strokeWidth="1.4" />
            <path d="M11 11l3.2 3.2" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
          </svg>
          <input
            ref={searchRef}
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search tools — press / to focus"
            autoComplete="off"
          />
        </label>
      </div>

      {atRoot && (
        <>
          <div className="home-section-head">
            <h2>Quick access</h2>
            <span>the tools used most</span>
          </div>
          <div className="grid grid-g4 home-quick" style={{ marginBottom: 22 }}>
            {QUICK_TOOLS.map((tool) => (
              <div key={tool.view} className="quick-tool" onClick={() => onNavigate(tool.view)}>
                <div className="qt-icon">{findNavItem(tool.view)?.icon}</div>
                <div>
                  <div className="qt-title">{tool.title}</div>
                  <div className="qt-sub">{tool.sub}</div>
                </div>
                <span className="qt-arrow">→</span>
              </div>
            ))}
          </div>

          {recentRuns.length > 0 && (
            <>
              <div className="home-section-head">
                <h2>Your recent runs</h2>
                <span>this session</span>
              </div>
              <div className="home-runs">
                {recentRuns.map((job) => (
                  <button key={job.id} type="button" className="home-run" onClick={() => onNavigate(job.view)}>
                    <div className="home-run__top">
                      <span className="home-run__tool">{findNavItem(job.view)?.label ?? job.view}</span>
                      <span className={`job-status-pill job-status-pill--${job.status}`}>{job.status}</span>
                    </div>
                    <div className="home-run__meta">
                      Started {new Date(job.startedAt).toLocaleTimeString()}
                      {job.endedAt !== null
                        ? ` · took ${((job.endedAt - job.startedAt) / 1000).toFixed(1)}s`
                        : ' · still running'}
                    </div>
                  </button>
                ))}
              </div>
            </>
          )}

          <div className="home-section-head">
            <h2>Modules</h2>
            <span>hover a module to see what is inside</span>
          </div>
          <div className="home-modules">
            {NAV_GROUPS.map((group) => (
              <button
                key={group.label}
                type="button"
                className="module-card"
                onMouseEnter={(e) => showTip(group, e.currentTarget)}
                onMouseLeave={() => setTip(null)}
                onFocus={(e) => showTip(group, e.currentTarget)}
                onBlur={() => setTip(null)}
                onClick={() => {
                  setTip(null)
                  setOpenModule(group.label)
                }}
              >
                <div className="module-card__top">
                  <div className="module-card__icon">{moduleIcon(group)}</div>
                  <div>
                    <h3>{group.label}</h3>
                    <div className="module-card__count">
                      {group.items.length} tool{group.items.length === 1 ? '' : 's'}
                    </div>
                  </div>
                </div>
                <p>{MODULE_DESC[group.label] ?? ''}</p>
                <span className="module-card__go">Open module →</span>
              </button>
            ))}
          </div>
        </>
      )}

      {moduleGroup && (
        <>
          <div className="home-back">
            <button type="button" className="link-btn" onClick={() => setOpenModule(null)}>
              ← All modules
            </button>
          </div>
          <div className="home-section-head">
            <h2>{moduleGroup.label}</h2>
            <span>{MODULE_DESC[moduleGroup.label] ?? ''}</span>
          </div>
          <div className="home-tools">
            {moduleGroup.items.map((tool) => (
              <ToolTile key={tool.view} tool={tool} onOpen={onNavigate} />
            ))}
          </div>
        </>
      )}

      {searching &&
        searchHits.map(({ group, tools }) => (
          <section key={group.label} style={{ marginBottom: 22 }}>
            <div className="home-section-head">
              <h2>{group.label}</h2>
            </div>
            <div className="home-tools">
              {tools.map((tool) => (
                <ToolTile key={tool.view} tool={tool} onOpen={onNavigate} />
              ))}
            </div>
          </section>
        ))}
      {searching && searchHits.length === 0 && <div className="home-empty">No tool matches that search.</div>}

      {tip && (
        <div
          ref={tipRef}
          role="tooltip"
          className="module-tip"
          style={{ left: tipPos?.left ?? -9999, top: tipPos?.top ?? -9999 }}
        >
          <b>{tip.group.label}</b>
          <div className="module-tip__desc">{MODULE_DESC[tip.group.label] ?? ''}</div>
          <ul>
            {tip.group.items.map((tool) => (
              <li key={tool.view}>
                {tool.label}
                {tool.badge && <i>{tool.badge}</i>}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}
