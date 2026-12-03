import { useEffect, useMemo, useState } from 'react'
import type { CSSProperties } from 'react'
import { daysOf, daysWorkedByTeam, teamKeyFor } from '../../utils/dipStandardize'
import type { DipAnalysis } from '../../utils/dipStandardize'
import Pager from '../common/Pager'
import type { DipIssue } from './DipStandardizeOverview'

interface DipStandardizePreviewTableProps {
  analysis: DipAnalysis
  selectedDay: number | null
  issue: DipIssue | null
  /** Show only the teams that work this many days (a bar of the "Teams by days worked" chart). */
  selectedWorkdays: number | null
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

// The standardized rows: the places, then the two columns that were rewritten (shaded) and the unique team code. Follows
// the day picked in the chart and the issue picked in the cards above. It fills the "Standardized records" tab of
// DipStandardizeRecords, which supplies the frame.
export default function DipStandardizePreviewTable({ analysis, selectedDay, issue, selectedWorkdays, onClear }: DipStandardizePreviewTableProps) {
  const [page, setPage] = useState(0)
  const { dayColumn, teamColumn, uniqueTeamColumn } = analysis

  const columns = useMemo(
    () =>
      Array.from(
        new Set(
          [analysis.stateColumn, analysis.lgaColumn, analysis.wardColumn, analysis.settlementColumn, dayColumn, teamColumn, uniqueTeamColumn].filter(
            (c): c is string => c !== null,
          ),
        ),
      ),
    [analysis, dayColumn, teamColumn, uniqueTeamColumn],
  )

  const teamDays = useMemo(() => daysWorkedByTeam(analysis.rows, analysis), [analysis])

  const filtered = useMemo(() => {
    const teamKey = (row: Record<string, string>) => ((uniqueTeamColumn ? row[uniqueTeamColumn] : teamColumn ? row[teamColumn] : '') ?? '').trim()
    return analysis.rows.filter((row) => {
      const days = dayColumn ? daysOf(row[dayColumn]) : []
      if (selectedDay !== null && !days.includes(selectedDay)) return false
      if (issue === 'no-day' && days.length > 0) return false
      if (issue === 'no-team' && teamKey(row) !== '') return false
      if (selectedWorkdays !== null) {
        const team = teamKeyFor(row, analysis)
        if (team === null || teamDays.get(team) !== selectedWorkdays) return false
      }
      return true
    })
  }, [analysis, dayColumn, teamColumn, uniqueTeamColumn, selectedDay, issue, selectedWorkdays, teamDays])

  useEffect(() => {
    setPage(0)
  }, [selectedDay, issue, selectedWorkdays, analysis])

  const totalPages = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE))
  const clamped = Math.min(page, totalPages - 1)
  const pageRows = filtered.slice(clamped * PAGE_SIZE, clamped * PAGE_SIZE + PAGE_SIZE)
  const filtering = selectedDay !== null || !!issue || selectedWorkdays !== null
  const rewritten = new Set([dayColumn, teamColumn])

  return (
    <div>
      <div style={{ fontSize: 11.5, color: 'var(--color-text-muted)', marginBottom: 10 }}>
        The standardized sheet of the download. Click a day or a days-worked bar in the charts, or a “No activity day” or “No team code” card, to filter.
      </div>
      {filtering && (
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap', marginBottom: 10 }}>
          {selectedDay !== null && <Chip label={`on Day ${selectedDay}`} />}
          {issue && <Chip label={issue === 'no-day' ? 'no activity day' : 'no team code'} />}
          {selectedWorkdays !== null && <Chip label={`teams working ${selectedWorkdays} ${selectedWorkdays === 1 ? 'day' : 'days'}`} />}
          <button
            type="button"
            onClick={onClear}
            style={{ background: 'transparent', border: 'none', color: 'var(--color-primary)', fontSize: 12, fontWeight: 600, cursor: 'pointer' }}
          >
            Clear filters
          </button>
        </div>
      )}

      <div style={{ overflowX: 'auto' }}>
        <table style={{ width: '100%', borderCollapse: 'collapse' }}>
          <thead>
            <tr>
              {columns.map((c) => (
                <th key={c} style={{ ...thStyle, background: rewritten.has(c) ? '#eaf1fb' : undefined }}>
                  {c}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {pageRows.map((row, i) => (
              <tr key={i}>
                {columns.map((c) => (
                  <td key={c} style={{ ...tdStyle, background: rewritten.has(c) ? '#f5f9fe' : undefined, fontWeight: rewritten.has(c) ? 600 : 400 }}>
                    {row[c]}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
        {filtered.length === 0 && (
          <div style={{ padding: 24, textAlign: 'center', color: 'var(--color-text-muted)', fontSize: 12.5 }}>No rows match these filters.</div>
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
