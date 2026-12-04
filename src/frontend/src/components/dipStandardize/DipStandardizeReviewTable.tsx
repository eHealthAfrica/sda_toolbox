import { useEffect, useMemo, useState } from 'react'
import type { CSSProperties, ReactNode } from 'react'
import type { DipAnalysis } from '../../utils/dipStandardize'
import { REVIEW_CODE_LABELS } from '../../utils/dipStandardize'
import Pager from '../common/Pager'

interface DipStandardizeReviewTableProps {
  analysis: DipAnalysis
  /** A place filter is on, so an empty list means none in that place, not none in the file. */
  inPlace?: boolean
}

const PAGE_SIZE = 10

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
  verticalAlign: 'top',
}

// The records that broke a rule, as they were uploaded (the QC Review sheet of the download): the row number in the
// upload, what to check, the places, and the day and team code as written and as standardized. One chip per kind of
// issue filters the list. It fills the "Records to review" tab of DipStandardizeRecords, which supplies the frame.
export default function DipStandardizeReviewTable({ analysis, inPlace = false }: DipStandardizeReviewTableProps) {
  const [code, setCode] = useState<string | null>(null)
  const [page, setPage] = useState(0)
  const { dayColumn, teamColumn } = analysis

  const columns = useMemo(() => {
    const present = new Set(analysis.reviewHeaders)
    const wanted = [
      'Source Row',
      'QC Issue',
      analysis.stateColumn,
      analysis.lgaColumn,
      analysis.wardColumn,
      analysis.settlementColumn,
      dayColumn,
      dayColumn ? `${dayColumn} (standardized)` : null,
      teamColumn,
      teamColumn ? `${teamColumn} (standardized)` : null,
    ]
    return Array.from(new Set(wanted.filter((c): c is string => c !== null && present.has(c))))
  }, [analysis, dayColumn, teamColumn])

  const filtered = useMemo(
    () => (code ? analysis.review.filter((row) => (row['QC Code'] ?? '').split(';').includes(code)) : analysis.review),
    [analysis.review, code],
  )

  useEffect(() => {
    setPage(0)
  }, [code, analysis])

  if (analysis.review.length === 0) {
    return (
      <div style={{ padding: 24, textAlign: 'center', color: 'var(--color-text-muted)', fontSize: 12.5 }}>
        {inPlace
          ? 'No records to review in this place.'
          : 'Every record passed the checks, so the QC Review sheet of the download is empty.'}
      </div>
    )
  }

  const totalPages = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE))
  const clamped = Math.min(page, totalPages - 1)
  const pageRows = filtered.slice(clamped * PAGE_SIZE, clamped * PAGE_SIZE + PAGE_SIZE)

  return (
    <div>
      <div style={{ fontSize: 11.5, color: 'var(--color-text-muted)', marginBottom: 10 }}>
        These records broke a rule and are on the QC Review sheet of the download, as uploaded. “Source Row” is the row in your
        file. A record is still standardized as far as it can be, with what could not be read kept as written.
      </div>

      <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginBottom: 10 }}>
        <Chip active={code === null} onClick={() => setCode(null)}>
          All · {analysis.review.length.toLocaleString()}
        </Chip>
        {analysis.reviewCounts.map((c) => (
          <Chip key={c.code} active={code === c.code} onClick={() => setCode(code === c.code ? null : c.code)}>
            {REVIEW_CODE_LABELS[c.code] ?? c.code} · {c.rows.toLocaleString()}
          </Chip>
        ))}
      </div>

      <div style={{ overflowX: 'auto' }}>
        <table style={{ width: '100%', borderCollapse: 'collapse' }}>
          <thead>
            <tr>
              {columns.map((c) => (
                <th key={c} style={thStyle}>
                  {c}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {pageRows.map((row, i) => (
              <tr key={i}>
                {columns.map((c) => (
                  <td
                    key={c}
                    style={{
                      ...tdStyle,
                      whiteSpace: c === 'QC Issue' ? 'normal' : 'nowrap',
                      minWidth: c === 'QC Issue' ? 280 : undefined,
                      background: c.endsWith('(standardized)') ? '#f5f9fe' : undefined,
                      fontWeight: c.endsWith('(standardized)') ? 600 : 400,
                    }}
                  >
                    {row[c]}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
        {filtered.length === 0 && (
          <div style={{ padding: 24, textAlign: 'center', color: 'var(--color-text-muted)', fontSize: 12.5 }}>No records to review match these filters.</div>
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

function Chip({ active, onClick, children }: { active: boolean; onClick: () => void; children: ReactNode }) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={active}
      style={{
        border: `1px solid ${active ? 'var(--color-primary)' : 'var(--color-border)'}`,
        background: active ? '#eaf1fb' : 'var(--color-surface)',
        color: active ? 'var(--color-primary)' : 'var(--color-text)',
        borderRadius: 20,
        padding: '2px 11px',
        fontSize: 11.5,
        fontWeight: active ? 600 : 400,
        cursor: 'pointer',
      }}
    >
      {children}
    </button>
  )
}
