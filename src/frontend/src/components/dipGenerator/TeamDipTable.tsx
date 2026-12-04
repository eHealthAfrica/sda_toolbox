import { useMemo, useState } from 'react'
import type { CSSProperties } from 'react'
import type { GeneratedTeamDip } from '../../types/dipGenerator'
import { TEAM_TYPE_COLOR, TEAM_TYPE_LABEL } from '../../utils/dipGeneratorFilter'
import type { TeamFilter } from '../../utils/dipGeneratorFilter'
import Pager from '../common/Pager'
import DipGeneratorFilterBar from './DipGeneratorFilterBar'

interface TeamDipTableProps {
  teams: GeneratedTeamDip[] // every generated team: the filter lists are read from them
  scoped: GeneratedTeamDip[] // the teams the filter leaves: the rows of this table
  onPreview: (key: string) => void
  onDownload: () => void
  onDownloadState: (state: string) => void
  selectedKey?: string | null
  // The filter is lifted to DipGeneratorPage so the chart's bars, the title cards and the preview follow it too.
  filter: TeamFilter
  onFilterChange: (filter: TeamFilter) => void
  hasStates: boolean
}

const PAGE_SIZE = 20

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
  padding: '8px 10px',
  borderBottom: '1px solid var(--color-border)',
  fontSize: 12,
  whiteSpace: 'nowrap',
}
const downloadButtonStyle: CSSProperties = {
  background: 'var(--color-surface)',
  border: '1px solid var(--color-primary)',
  color: 'var(--color-primary)',
  borderRadius: 'var(--radius-md)',
  padding: '7px 14px',
  fontSize: 12,
  fontWeight: 600,
  cursor: 'pointer',
}

// A full run can produce thousands of team PDFs (3,000+ in the illustrative
// Kebbi-scale scenario used during design, several times that across states),
// so — unlike DipMergerTable, where one row per LGA never needs pagination —
// this table paginates the same way ValidateRecordsTable does. The filter bar
// sits in this frame (state, LGA, ward, team type and search); it is the
// page's one filter, so the cards, chart and preview above follow it. While a
// state is chosen, a second download button takes just that state.
export default function TeamDipTable({
  teams,
  scoped,
  onPreview,
  onDownload,
  onDownloadState,
  selectedKey,
  filter,
  onFilterChange,
  hasStates,
}: TeamDipTableProps) {
  const [page, setPage] = useState(0)

  const totalPages = Math.max(1, Math.ceil(scoped.length / PAGE_SIZE))
  const clampedPage = Math.min(page, totalPages - 1)
  const pageRows = scoped.slice(clampedPage * PAGE_SIZE, clampedPage * PAGE_SIZE + PAGE_SIZE)
  const stateTeams = useMemo(() => (filter.state ? teams.filter((t) => t.state === filter.state).length : 0), [teams, filter.state])

  return (
    <div
      style={{
        background: 'var(--color-surface)',
        border: '1px solid var(--color-border)',
        borderRadius: 'var(--radius-lg)',
        boxShadow: 'var(--shadow-sm)',
        padding: '16px 18px',
      }}
    >
      <div style={{ fontSize: 13, fontWeight: 600, marginBottom: 12 }}>
        Team DIPs ({scoped.length.toLocaleString()}
        {scoped.length === teams.length ? '' : ` of ${teams.length.toLocaleString()}`})
      </div>
      <DipGeneratorFilterBar
        teams={teams}
        filter={filter}
        onChange={(next) => {
          onFilterChange(next)
          setPage(0)
        }}
        hasStates={hasStates}
      />
      <div style={{ display: 'flex', gap: 10, alignItems: 'center', marginBottom: 10, flexWrap: 'wrap', justifyContent: 'flex-end' }}>
        {hasStates && filter.state && (
          <button type="button" onClick={() => onDownloadState(filter.state)} style={downloadButtonStyle}>
            ⬇ Download {filter.state} ({stateTeams.toLocaleString()} PDFs)
          </button>
        )}
        <button type="button" onClick={onDownload} style={downloadButtonStyle}>
          ⬇ Download all (DIP Output.zip)
        </button>
      </div>
      <div style={{ overflowX: 'auto' }}>
        <table style={{ width: '100%', borderCollapse: 'collapse' }}>
          <thead>
            <tr>
              {hasStates && <th style={thStyle}>State</th>}
              <th style={thStyle}>LGA</th>
              <th style={thStyle}>Ward</th>
              <th style={thStyle}>Team</th>
              <th style={thStyle}>Type</th>
              <th style={thStyle}>Output file</th>
              <th style={thStyle}>Pages</th>
              <th style={thStyle}>Day(s)</th>
              <th style={thStyle}></th>
            </tr>
          </thead>
          <tbody>
            {pageRows.length === 0 && (
              <tr>
                <td colSpan={hasStates ? 9 : 8} style={{ ...tdStyle, textAlign: 'center', padding: 22, color: 'var(--color-text-muted)' }}>
                  No team DIPs match these filters.
                </td>
              </tr>
            )}
            {pageRows.map((t) => {
              const active = selectedKey === t.key
              return (
                <tr key={t.key} onClick={() => onPreview(t.key)} style={{ background: active ? '#eaf1fb' : undefined, cursor: 'pointer' }}>
                  {hasStates && <td style={{ ...tdStyle, fontWeight: 600 }}>{t.state || '—'}</td>}
                  <td style={tdStyle}>{t.lga}</td>
                  <td style={tdStyle}>{t.ward}</td>
                  <td style={tdStyle}>{t.teamCode}</td>
                  <td style={tdStyle}>
                    <span
                      title={TEAM_TYPE_LABEL[t.teamType]}
                      style={{
                        display: 'inline-block',
                        padding: '1px 8px',
                        borderRadius: 20,
                        fontSize: 10.5,
                        fontWeight: 700,
                        color: TEAM_TYPE_COLOR[t.teamType],
                        border: `1px solid ${TEAM_TYPE_COLOR[t.teamType]}`,
                      }}
                    >
                      {t.teamType}
                    </span>
                  </td>
                  <td style={tdStyle}>{t.filename}</td>
                  <td style={tdStyle}>
                    {t.pages.toLocaleString()}
                    {t.pages > 1 && <span style={{ color: '#92680a' }}> ⚠</span>}
                  </td>
                  <td style={tdStyle}>{t.days?.join(', ') ?? '—'}</td>
                  <td style={tdStyle}>
                    <button
                      onClick={(e) => {
                        e.stopPropagation()
                        onPreview(t.key)
                      }}
                      style={{
                        display: 'inline-block',
                        padding: '1px 8px',
                        borderRadius: 20,
                        fontSize: 10.5,
                        fontWeight: 600,
                        background: active ? 'var(--color-good)' : '#e9f8e9',
                        color: active ? '#fff' : '#0ca30c',
                        border: 'none',
                        cursor: 'pointer',
                      }}
                    >
                      {active ? '● Previewing' : 'Preview'}
                    </button>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      <Pager
        page={clampedPage}
        totalPages={totalPages}
        totalCount={scoped.length}
        pageCount={pageRows.length}
        onPrev={() => setPage((p) => Math.max(0, p - 1))}
        onNext={() => setPage((p) => Math.min(totalPages - 1, p + 1))}
      />
    </div>
  )
}
