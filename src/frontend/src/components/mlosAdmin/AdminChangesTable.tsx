import { useMemo, useState } from 'react'
import type { CSSProperties } from 'react'
import type { AdminChange, AdminChangeSet, ChangeKind } from '../../utils/adminChanges'
import { CHANGE_LEVEL_LABELS, visibleSpaces } from '../../utils/adminChanges'
import { downloadCsv } from '../../utils/csvExport'
import Pager from '../common/Pager'

interface AdminChangesTableProps {
  set: AdminChangeSet
  /** Name of the standardized file; the changes CSV is named after it. */
  baseName: string
}

type Filter = 'all' | ChangeKind

const PAGE_SIZE = 50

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
const tdStyle: CSSProperties = { padding: '8px 10px', borderBottom: '1px solid var(--color-border)', fontSize: 12.5 }
const codeStyle: CSSProperties = {
  fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace',
  fontSize: 11.5,
  background: 'var(--color-bg)',
  padding: '2px 6px',
  borderRadius: 5,
  whiteSpace: 'pre',
}

function chip(kind: ChangeKind): CSSProperties {
  return {
    display: 'inline-block',
    fontSize: 11,
    fontWeight: 600,
    padding: '3px 9px',
    borderRadius: 20,
    background: kind === 'merged' ? '#fff6e2' : 'var(--color-bg)',
    color: kind === 'merged' ? '#8a5a00' : 'var(--color-text-secondary)',
  }
}

// The names the run changed, one row per name as the upload spells it: what it became, how many rows carry it, and
// whether it was only respelled ("renamed") or matched to the same name as another spelling ("merged"), which is what
// lowers the unique counts in the ingest note. Merged rows are listed first and shaded, since those are the ones worth
// checking.
export default function AdminChangesTable({ set, baseName }: AdminChangesTableProps) {
  const [filter, setFilter] = useState<Filter>('all')
  const [page, setPage] = useState(0)

  const filtered = useMemo<AdminChange[]>(
    () => (filter === 'all' ? set.changes : set.changes.filter((c) => c.kind === filter)),
    [set.changes, filter],
  )
  const totalPages = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE))
  const clamped = Math.min(page, totalPages - 1)
  const pageRows = useMemo(
    () => filtered.slice(clamped * PAGE_SIZE, clamped * PAGE_SIZE + PAGE_SIZE),
    [filtered, clamped],
  )

  function choose(next: Filter) {
    setFilter(next)
    setPage(0)
  }

  function handleDownload() {
    downloadCsv(
      `${baseName.replace(/\.csv$/i, '')}_changes.csv`,
      set.changes.map((c) => ({
        level: CHANGE_LEVEL_LABELS[c.level],
        where: c.where,
        in_upload: c.from,
        standardized_to: c.to,
        rows: c.rows,
        result: c.kind,
      })),
    )
  }

  const options: { value: Filter; label: string; count: number }[] = [
    { value: 'all', label: 'All', count: set.changes.length },
    { value: 'renamed', label: 'Renamed', count: set.renamed },
    { value: 'merged', label: 'Merged', count: set.merged },
  ]

  return (
    <div
      style={{
        background: 'var(--color-surface)',
        border: '1px solid var(--color-border)',
        borderRadius: 'var(--radius-lg)',
        boxShadow: 'var(--shadow-sm)',
        padding: '16px 18px',
        marginTop: 16,
        marginBottom: 24,
      }}
    >
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 10, flexWrap: 'wrap', marginBottom: 10 }}>
        <div>
          <h2 style={{ fontSize: 13, margin: '0 0 2px' }}>Names that changed</h2>
          <div style={{ fontSize: 11.5, color: 'var(--color-text-muted)' }}>
            {set.changes.length.toLocaleString('en-US')} names changed: {set.renamed.toLocaleString('en-US')} renamed,{' '}
            {set.merged.toLocaleString('en-US')} merged into another spelling
          </div>
        </div>
        <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap' }}>
          <div
            role="group"
            aria-label="Filter changes"
            style={{ display: 'inline-flex', gap: 2, padding: 2, border: '1px solid var(--color-border)', borderRadius: 8, background: 'var(--color-surface-2)' }}
          >
            {options.map((option) => (
              <button
                key={option.value}
                type="button"
                aria-pressed={filter === option.value}
                onClick={() => choose(option.value)}
                style={{
                  font: 'inherit',
                  fontSize: 11.5,
                  fontWeight: 600,
                  border: 0,
                  borderRadius: 6,
                  padding: '5px 11px',
                  cursor: 'pointer',
                  background: filter === option.value ? '#eaf1fb' : 'none',
                  color: filter === option.value ? 'var(--color-primary)' : 'var(--color-text-secondary)',
                }}
              >
                {option.label} ({option.count.toLocaleString('en-US')})
              </button>
            ))}
          </div>
          <button
            type="button"
            onClick={handleDownload}
            disabled={set.changes.length === 0}
            style={{
              background: 'var(--color-surface)',
              border: '1px solid var(--color-border)',
              borderRadius: 'var(--radius-md)',
              padding: '6px 12px',
              fontSize: 12,
              fontWeight: 600,
              cursor: set.changes.length === 0 ? 'default' : 'pointer',
            }}
          >
            ⬇ Download changes CSV
          </button>
        </div>
      </div>

      {filtered.length === 0 ? (
        <div style={{ padding: 32, textAlign: 'center', color: 'var(--color-text-muted)', fontSize: 13 }}>
          {set.changes.length === 0 ? 'No state, LGA or ward name was changed.' : 'No names in this group.'}
        </div>
      ) : (
        <>
          <div style={{ overflowX: 'auto' }}>
            <table style={{ width: '100%', borderCollapse: 'collapse', minWidth: 560 }}>
              <thead>
                <tr>
                  <th style={thStyle}>Level</th>
                  <th style={thStyle}>Where</th>
                  <th style={thStyle}>In upload</th>
                  <th style={thStyle}>Standardized to</th>
                  <th style={{ ...thStyle, textAlign: 'right' }}>Rows</th>
                  <th style={thStyle}>Result</th>
                </tr>
              </thead>
              <tbody>
                {pageRows.map((change, i) => (
                  <tr key={`${change.level}|${change.where}|${change.from}|${change.to}|${i}`} style={change.kind === 'merged' ? { background: '#fffaf0' } : undefined}>
                    <td style={tdStyle}>{CHANGE_LEVEL_LABELS[change.level]}</td>
                    <td style={tdStyle}>{change.where || '—'}</td>
                    <td style={tdStyle}>
                      <code style={codeStyle}>{visibleSpaces(change.from)}</code>
                    </td>
                    <td style={{ ...tdStyle, fontWeight: 600 }}>{change.to}</td>
                    <td style={{ ...tdStyle, textAlign: 'right', fontVariantNumeric: 'tabular-nums' }}>{change.rows.toLocaleString('en-US')}</td>
                    <td style={tdStyle}>
                      <span style={chip(change.kind)}>{change.kind}</span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pager
            page={clamped}
            totalPages={totalPages}
            totalCount={filtered.length}
            pageCount={pageRows.length}
            onPrev={() => setPage((p) => Math.max(0, p - 1))}
            onNext={() => setPage((p) => Math.min(totalPages - 1, p + 1))}
          />
        </>
      )}

      <div style={{ fontSize: 11, color: 'var(--color-text-muted)', marginTop: 10 }}>
        A <b>·</b> marks a stray space in the name as uploaded. <b>Merged</b> means two or more spellings were matched to
        the same boundary name, so the unique count goes down.
      </div>
    </div>
  )
}
