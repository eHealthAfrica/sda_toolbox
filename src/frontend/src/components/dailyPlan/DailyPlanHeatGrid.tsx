import { useState } from 'react'
import type { DailyPlanAnalysis } from '../../utils/dailyPlanAggregate'

interface DailyPlanHeatGridProps {
  analysis: DailyPlanAnalysis
  selectedDay: string | null
  selectedLga: string | null
  onSelectDay: (day: string | null) => void
  onSelectLga: (lga: string | null) => void
}

const SHOWN = 12
const BASE = '44, 95, 158'

// One row per LGA, one column per campaign day; each cell is how many settlements that LGA has on that day, shaded
// from light to dark against the busiest cell. Day headings and LGA names filter the table below.
export default function DailyPlanHeatGrid({ analysis, selectedDay, selectedLga, onSelectDay, onSelectLga }: DailyPlanHeatGridProps) {
  const [showAll, setShowAll] = useState(false)
  const { lgaRows, dayColumns } = analysis
  if (lgaRows.length === 0 || dayColumns.length === 0) return null

  const rows = showAll ? lgaRows : lgaRows.slice(0, SHOWN)
  const max = Math.max(1, ...lgaRows.flatMap((r) => r.perDay))
  const columns = `minmax(130px, 190px) repeat(${dayColumns.length}, minmax(48px, 1fr)) 84px`

  return (
    <div
      style={{
        background: 'var(--color-surface)',
        border: '1px solid var(--color-border)',
        borderRadius: 'var(--radius-lg)',
        boxShadow: 'var(--shadow-sm)',
        padding: 16,
        marginBottom: 16,
      }}
    >
      <h2 style={{ fontSize: 13, margin: '0 0 3px' }}>LGA by day</h2>
      <div style={{ fontSize: 11.5, color: 'var(--color-text-muted)', marginBottom: 12 }}>
        Settlements each LGA has on each day, shaded against the busiest cell ({max.toLocaleString()}). Click a day or an
        LGA to filter the table below.
      </div>
      <div style={{ overflowX: 'auto' }}>
        <div style={{ minWidth: 220 + dayColumns.length * 52, display: 'flex', flexDirection: 'column', gap: 4 }}>
          <div style={{ display: 'grid', gridTemplateColumns: columns, gap: 4, textAlign: 'center' }}>
            <span />
            {dayColumns.map((day) => {
              const picked = selectedDay === day
              return (
                <button
                  key={day}
                  type="button"
                  onClick={() => onSelectDay(picked ? null : day)}
                  aria-pressed={picked}
                  style={{
                    border: 0,
                    borderRadius: 4,
                    padding: '3px 0',
                    fontSize: 11,
                    cursor: 'pointer',
                    background: picked ? '#17212B' : 'transparent',
                    color: picked ? '#fff' : 'var(--color-text-secondary)',
                    fontWeight: picked ? 600 : 400,
                    opacity: selectedDay && !picked ? 0.35 : 1,
                  }}
                >
                  {day}
                </button>
              )
            })}
            <span style={{ fontSize: 11, color: 'var(--color-text-muted)', padding: '3px 0' }}>Settlements</span>
          </div>

          {rows.map((row) => {
            const picked = selectedLga === row.key
            return (
              <div key={row.key} style={{ display: 'grid', gridTemplateColumns: columns, gap: 4, alignItems: 'stretch' }}>
                <button
                  type="button"
                  onClick={() => onSelectLga(picked ? null : row.key)}
                  aria-pressed={picked}
                  title="Filter the table to this LGA"
                  style={{
                    border: 0,
                    background: picked ? '#17212B' : 'transparent',
                    color: picked ? '#fff' : 'var(--color-text)',
                    fontWeight: picked ? 600 : 400,
                    fontSize: 12,
                    textAlign: 'left',
                    padding: '6px 6px',
                    borderRadius: 4,
                    cursor: 'pointer',
                    overflow: 'hidden',
                    textOverflow: 'ellipsis',
                    whiteSpace: 'nowrap',
                    opacity: selectedLga && !picked ? 0.45 : 1,
                  }}
                >
                  {row.label}
                </button>
                {row.perDay.map((count, i) => {
                  const strength = count / max
                  const dim = selectedDay && selectedDay !== dayColumns[i]
                  return (
                    <div
                      key={dayColumns[i]}
                      title={`${row.label} · ${dayColumns[i]}: ${count.toLocaleString()} settlements`}
                      style={{
                        background: count === 0 ? 'var(--color-bg)' : `rgba(${BASE}, ${0.12 + strength * 0.88})`,
                        color: count === 0 ? 'var(--color-text-muted)' : strength > 0.5 ? '#fff' : 'var(--color-text)',
                        borderRadius: 4,
                        fontSize: 11.5,
                        textAlign: 'center',
                        padding: '6px 0',
                        opacity: dim ? 0.3 : 1,
                      }}
                    >
                      {count === 0 ? '·' : count.toLocaleString()}
                    </div>
                  )
                })}
                <div style={{ fontSize: 12, textAlign: 'right', padding: '6px 4px', color: 'var(--color-text-muted)' }}>
                  {row.settlements.toLocaleString()}
                </div>
              </div>
            )
          })}
        </div>
      </div>
      {lgaRows.length > SHOWN && (
        <button
          type="button"
          onClick={() => setShowAll((v) => !v)}
          style={{
            marginTop: 10,
            background: 'transparent',
            border: 'none',
            color: 'var(--color-primary)',
            fontSize: 12,
            fontWeight: 600,
            cursor: 'pointer',
            padding: 0,
          }}
        >
          {showAll ? 'Show the busiest LGAs only' : `Show all ${lgaRows.length.toLocaleString()} LGAs`}
        </button>
      )}
    </div>
  )
}
