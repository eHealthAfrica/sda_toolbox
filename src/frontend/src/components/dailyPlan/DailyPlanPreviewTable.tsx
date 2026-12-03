import { useEffect, useMemo, useState } from 'react'
import type { CSSProperties } from 'react'
import type { DailyPlanAnalysis } from '../../utils/dailyPlanAggregate'
import { isYes, lgaKeyOf } from '../../utils/dailyPlanAggregate'
import Pager from '../common/Pager'

interface DailyPlanPreviewTableProps {
  analysis: DailyPlanAnalysis
  selectedDay: string | null
  selectedLga: string | null
  onClear: () => void
}

const PAGE_SIZE = 15

const thStyle: CSSProperties = {
  textAlign: 'left',
  fontSize: 10.5,
  textTransform: 'uppercase',
  letterSpacing: '0.03em',
  color: 'var(--color-text-muted)',
  fontWeight: 600,
  padding: '8px 10px',
  borderBottom: '1px solid var(--color-border)',
  whiteSpace: 'nowrap',
}
const tdStyle: CSSProperties = {
  padding: '7px 10px',
  borderBottom: '1px solid var(--color-border)',
  fontSize: 12,
  whiteSpace: 'nowrap',
}

// The expanded plan row by row: the places and one tick per day. Follows the day and LGA picked in the charts and the
// grid above (a day keeps only the settlements marked on it); Clear removes the filters.
export default function DailyPlanPreviewTable({ analysis, selectedDay, selectedLga, onClear }: DailyPlanPreviewTableProps) {
  const [page, setPage] = useState(0)
  const { lgaColumn, wardColumn, settlementColumn, dayColumns } = analysis
  const placeColumns = [analysis.stateColumn, lgaColumn, wardColumn, settlementColumn].filter((c): c is string => c !== null)

  const filtered = useMemo(
    () =>
      analysis.rows.filter(
        (row) =>
          (!selectedLga || !lgaColumn || lgaKeyOf(row, analysis) === selectedLga) &&
          (!selectedDay || isYes(row[selectedDay])),
      ),
    [analysis, selectedDay, selectedLga, lgaColumn],
  )

  useEffect(() => {
    setPage(0)
  }, [selectedDay, selectedLga])

  const totalPages = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE))
  const clamped = Math.min(page, totalPages - 1)
  const pageRows = filtered.slice(clamped * PAGE_SIZE, clamped * PAGE_SIZE + PAGE_SIZE)
  const filtering = !!selectedDay || !!selectedLga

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
      <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap', marginBottom: 10 }}>
        <h2 style={{ fontSize: 13, margin: 0 }}>Plan rows</h2>
        {selectedLga && <Chip label={analysis.lgaRows.find((r) => r.key === selectedLga)?.label ?? selectedLga} />}
        {selectedDay && <Chip label={`on ${selectedDay}`} />}
        {filtering && (
          <button
            type="button"
            onClick={onClear}
            style={{ background: 'transparent', border: 'none', color: 'var(--color-primary)', fontSize: 12, fontWeight: 600, cursor: 'pointer' }}
          >
            Clear filters
          </button>
        )}
      </div>

      <div style={{ overflowX: 'auto' }}>
        <table style={{ width: '100%', borderCollapse: 'collapse' }}>
          <thead>
            <tr>
              {placeColumns.map((c) => (
                <th key={c} style={thStyle}>
                  {c}
                </th>
              ))}
              {dayColumns.map((d) => (
                <th key={d} style={{ ...thStyle, textAlign: 'center', opacity: selectedDay && selectedDay !== d ? 0.4 : 1 }}>
                  {d}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {pageRows.map((row, i) => (
              <tr key={i}>
                {placeColumns.map((c) => (
                  <td key={c} style={tdStyle}>
                    {row[c]}
                  </td>
                ))}
                {dayColumns.map((d) => (
                  <td
                    key={d}
                    style={{
                      ...tdStyle,
                      textAlign: 'center',
                      color: 'var(--color-primary)',
                      fontWeight: 700,
                      opacity: selectedDay && selectedDay !== d ? 0.4 : 1,
                    }}
                  >
                    {isYes(row[d]) ? '✓' : ''}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
        {filtered.length === 0 && (
          <div style={{ padding: 24, textAlign: 'center', color: 'var(--color-text-muted)', fontSize: 12.5 }}>
            No settlements match these filters.
          </div>
        )}
      </div>

      <Pager
        page={clamped}
        totalPages={totalPages}
        totalCount={filtered.length}
        pageCount={pageRows.length}
        onPrev={() => setPage(Math.max(0, clamped - 1))}
        onNext={() => setPage(Math.min(totalPages - 1, clamped + 1))}
      />
    </div>
  )
}

function Chip({ label }: { label: string }) {
  return (
    <span
      style={{
        background: '#eaf1fb',
        border: '1px solid var(--color-primary)',
        color: 'var(--color-primary)',
        borderRadius: 20,
        padding: '1px 10px',
        fontSize: 11.5,
        fontWeight: 600,
      }}
    >
      {label}
    </span>
  )
}
