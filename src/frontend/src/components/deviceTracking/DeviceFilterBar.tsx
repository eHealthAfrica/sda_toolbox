import { useMemo, useState } from 'react'
import type { CSSProperties } from 'react'
import type { DayInfo } from '../../utils/deviceTrackingAggregate'
import type { Scope } from '../../utils/deviceTrackingEngine'

interface DeviceFilterBarProps {
  stateOptions: string[]
  lgaOptions: string[]
  wardOptions: string[]
  scope: Scope
  onScopeChange: (scope: Scope) => void
  // Every day in the result, and the selected range as indices into it.
  days: DayInfo[]
  from: number
  to: number
  onRangeChange: (from: number, to: number) => void
  onReset: () => void
  rangeLabel: string
}

const MONTHS_LONG = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']

interface MonthDef {
  title: string
  // 0 = Monday
  firstWeekday: number
  length: number
  // day of month -> index into `days`
  indexByDay: Map<number, number>
}

function buildMonths(days: DayInfo[]): MonthDef[] {
  const byMonth = new Map<string, MonthDef>()
  days.forEach((d, i) => {
    const [y, m, dd] = d.key.split('-').map(Number)
    const key = `${y}-${m}`
    let month = byMonth.get(key)
    if (!month) {
      month = {
        title: `${MONTHS_LONG[m - 1]} ${y}`,
        firstWeekday: (new Date(Date.UTC(y, m - 1, 1)).getUTCDay() + 6) % 7,
        length: new Date(Date.UTC(y, m, 0)).getUTCDate(),
        indexByDay: new Map(),
      }
      byMonth.set(key, month)
    }
    month.indexByDay.set(dd, i)
  })
  return Array.from(byMonth.values())
}

// Same look as the filter bar on the DIP Generator page (and the cards around it): one white frame with a
// hairline border, small muted labels above plain controls, the page's blue for what is selected.
const labelStyle: CSSProperties = {
  display: 'flex',
  flexDirection: 'column',
  flex: '1 1 120px',
  minWidth: 0,
  gap: 6,
  fontSize: 12,
  color: 'var(--color-text-muted)',
  fontWeight: 600,
}
const controlStyle: CSSProperties = {
  border: '1px solid var(--color-border)',
  borderRadius: 'var(--radius-md)',
  background: 'var(--color-surface-2)',
  padding: '10px 12px',
  fontSize: 13.5,
  color: 'var(--color-text)',
  width: '100%',
  minWidth: 0,
  font: 'inherit',
}
const ghostButton: CSSProperties = {
  border: '1px solid var(--color-border)',
  background: 'var(--color-surface-2)',
  color: 'var(--color-primary)',
  borderRadius: 'var(--radius-md)',
  padding: '10px 18px',
  fontSize: 13,
  fontWeight: 600,
  cursor: 'pointer',
}

// The area filters (state / LGA / ward) and the date-range picker, in one bar at the top of the page. Every chart,
// list and download follows both. The calendar only lets you pick days that are in the result; the first click sets
// the start, the second the end.
export default function DeviceFilterBar({ stateOptions, lgaOptions, wardOptions, scope, onScopeChange, days, from, to, onRangeChange, onReset, rangeLabel }: DeviceFilterBarProps) {
  const [open, setOpen] = useState(false)
  const [anchor, setAnchor] = useState<number | null>(null)
  const months = useMemo(() => buildMonths(days), [days])

  const a = Math.min(from, to)
  const b = Math.max(from, to)
  const buttonLabel = days.length === 0 ? '—' : a === b ? days[a].long : `${days[a].long} – ${days[b].long}`

  function pickDay(i: number) {
    if (anchor === null) {
      onRangeChange(i, i)
      setAnchor(i)
    } else {
      onRangeChange(Math.min(anchor, i), Math.max(anchor, i))
      setAnchor(null)
    }
  }

  function cellStyle(inData: boolean, i: number): CSSProperties {
    const base: CSSProperties = { height: 40, borderRadius: 'var(--radius-md)', fontSize: 13.5, padding: 0 }
    if (!inData) return { ...base, border: 0, background: 'transparent', color: 'var(--color-text-muted)', cursor: 'default', opacity: 0.5 }
    const selected = i >= a && i <= b
    const edge = i === a || i === b || anchor === i
    if (edge) return { ...base, border: 0, background: 'var(--color-primary)', color: '#fff', fontWeight: 600, cursor: 'pointer' }
    if (selected) return { ...base, border: 0, background: '#cfe0f6', color: 'var(--color-text)', cursor: 'pointer' }
    return { ...base, border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text)', cursor: 'pointer' }
  }

  return (
    <div
      role="group"
      aria-label="Filter the dashboard"
      style={{ padding: '18px 20px', background: 'var(--color-surface-2)', border: '1px solid var(--color-border)', borderRadius: 'var(--radius-md)' }}
    >
      <div style={{ display: 'flex', alignItems: 'flex-end', gap: 16, flexWrap: 'wrap' }}>
        <label style={labelStyle}>
          State
          <select id="dt-state" value={scope.state ?? ''} onChange={(e) => onScopeChange({ state: e.target.value || null, lga: null, ward: null })} style={controlStyle}>
            <option value="">All states</option>
            {stateOptions.map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>
        </label>
        <label style={labelStyle}>
          LGA
          <select
            id="dt-lga"
            value={scope.lga ?? ''}
            disabled={!scope.state}
            onChange={(e) => onScopeChange({ state: scope.state, lga: e.target.value || null, ward: null })}
            style={{ ...controlStyle, opacity: scope.state ? 1 : 0.6 }}
          >
            <option value="">{scope.state ? 'All LGAs' : 'Pick a state first'}</option>
            {lgaOptions.map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>
        </label>
        <label style={labelStyle}>
          Ward
          <select
            id="dt-ward"
            value={scope.ward ?? ''}
            disabled={!scope.lga}
            onChange={(e) => onScopeChange({ ...scope, ward: e.target.value || null })}
            style={{ ...controlStyle, opacity: scope.lga ? 1 : 0.6 }}
          >
            <option value="">{scope.lga ? 'All wards' : 'Pick an LGA first'}</option>
            {wardOptions.map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>
        </label>

        <div style={{ ...labelStyle, flex: '1.6 1 210px', position: 'relative' }}>
          <span id="dt-dates-label">Dates</span>
          <button
            type="button"
            onClick={() => {
              setOpen((v) => !v)
              setAnchor(null)
            }}
            aria-haspopup="dialog"
            aria-expanded={open}
            aria-labelledby="dt-dates-label"
            disabled={days.length === 0}
            style={{ ...controlStyle, display: 'inline-flex', alignItems: 'center', gap: 10, cursor: 'pointer', textAlign: 'left', fontWeight: 400 }}
          >
            <svg aria-hidden width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="var(--color-primary)" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <rect x="3" y="5" width="18" height="16" rx="2" />
              <path d="M16 3v4M8 3v4M3 10h18" />
            </svg>
            <span style={{ flex: 1, minWidth: 0, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{buttonLabel}</span>
            <svg aria-hidden width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="var(--color-text-muted)" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="m6 9 6 6 6-6" />
            </svg>
          </button>

          {open && (
            <div
              role="dialog"
              aria-label="Choose a date range"
              style={{
                position: 'absolute',
                top: '100%',
                left: 0,
                marginTop: 6,
                zIndex: 30,
                background: 'var(--color-surface-2)',
                border: '1px solid var(--color-border)',
                borderRadius: 'var(--radius-lg)',
                boxShadow: '0 12px 32px rgba(11, 11, 11, 0.14)',
                padding: 20,
                display: 'flex',
                flexDirection: 'column',
                gap: 16,
                width: 'max-content',
                maxWidth: 'calc(100vw - 48px)',
                fontWeight: 400,
              }}
            >
              <div style={{ fontSize: 13, color: 'var(--color-text-secondary)' }}>
                {anchor !== null
                  ? `Start: ${days[anchor].long}. Now pick the last day (or the same day again for one day).`
                  : 'Pick the first day, then the last. Only days in the result can be chosen.'}
              </div>
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 28 }}>
                {months.map((m) => (
                  <div key={m.title} style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                    <div style={{ fontSize: 14, fontWeight: 600, textAlign: 'center', color: 'var(--color-text)', marginBottom: 2 }}>{m.title}</div>
                    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(7, 42px)', gap: 3, fontSize: 12, color: 'var(--color-text-muted)', textAlign: 'center' }}>
                      {['Mo', 'Tu', 'We', 'Th', 'Fr', 'Sa', 'Su'].map((d) => (
                        <span key={d}>{d}</span>
                      ))}
                    </div>
                    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(7, 42px)', gap: 3 }}>
                      {Array.from({ length: m.firstWeekday }, (_, k) => (
                        <span key={`pad-${k}`} />
                      ))}
                      {Array.from({ length: m.length }, (_, k) => {
                        const dayNum = k + 1
                        const i = m.indexByDay.get(dayNum)
                        const inData = i !== undefined
                        return (
                          <button
                            key={dayNum}
                            type="button"
                            disabled={!inData}
                            onClick={() => inData && pickDay(i)}
                            aria-pressed={inData ? i >= a && i <= b : undefined}
                            aria-label={inData ? `${days[i].long}${i >= a && i <= b ? ', selected' : ''}` : `${dayNum} ${m.title}, not in the result`}
                            style={cellStyle(inData, i ?? -1)}
                          >
                            {dayNum}
                          </button>
                        )
                      })}
                    </div>
                  </div>
                ))}
              </div>
              <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 8, justifyContent: 'space-between' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 14, fontSize: 12, color: 'var(--color-text-muted)' }}>
                  <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                    <span style={{ width: 14, height: 14, borderRadius: 3, background: 'var(--color-primary)' }} />
                    Selected
                  </span>
                  <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                    <span style={{ width: 14, height: 14, borderRadius: 3, background: 'var(--color-surface)', border: '1px solid var(--color-border)' }} />
                    Day in the result
                  </span>
                </div>
                <div style={{ display: 'flex', gap: 8 }}>
                  <button
                    type="button"
                    onClick={() => {
                      onRangeChange(0, days.length - 1)
                      setAnchor(null)
                    }}
                    style={ghostButton}
                  >
                    All days
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setOpen(false)
                      setAnchor(null)
                    }}
                    style={{ ...ghostButton, border: '1px solid var(--color-primary)', background: 'var(--color-primary)', color: '#fff' }}
                  >
                    Done
                  </button>
                </div>
              </div>
            </div>
          )}
        </div>

        <button type="button" onClick={onReset} style={{ ...ghostButton, flex: 'none', whiteSpace: 'nowrap' }}>
          Reset all
        </button>
      </div>
      <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap', marginTop: 16, paddingTop: 14, borderTop: '1px solid var(--color-border)', fontSize: 12, color: 'var(--color-text-muted)' }}>
        <span style={{ color: 'var(--color-text-secondary)', fontSize: 13 }}>{rangeLabel}</span>
        <span style={{ marginLeft: 'auto' }}>Applies to every chart, list and download on this page.</span>
      </div>
    </div>
  )
}
