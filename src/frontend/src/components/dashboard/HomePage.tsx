import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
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
      <div className="home-head">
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
