import { useMemo, useState } from 'react'
import { fetchDataThresholds, fetchJobs } from '../../api/client'
import type { DataThreshold, JobRow } from '../../types/jobs'
import { countFindings, findingLabel, parseDataWarning } from '../../utils/dataWarnings'
import { relativeTime } from '../../utils/reliability'
import { Card, EmptyNote, buttonStyle, monoStyle, tdStyle, thStyle } from '../reliability/reliabilityShared'
import { useAdminData } from './useAdminData'

function formatThreshold(t: DataThreshold, n: number): string {
  if (t.kind === 'share') return `${Number((n * 100).toFixed(2))}%`
  if (t.kind === 'ratio') return `${n}×`
  return String(n)
}

function ThresholdsTable({ thresholds }: { thresholds: DataThreshold[] }) {
  return (
    <div style={{ overflowX: 'auto' }}>
      <table style={{ width: '100%', borderCollapse: 'collapse', minWidth: 640 }}>
        <thead>
          <tr>
            <th style={thStyle}>Limit</th>
            <th style={{ ...thStyle, textAlign: 'right' }}>In force</th>
            <th style={{ ...thStyle, textAlign: 'right' }}>Default</th>
            <th style={thStyle}>What it does</th>
          </tr>
        </thead>
        <tbody>
          {thresholds.map((t) => (
            <tr key={t.name}>
              <td style={{ ...tdStyle, ...monoStyle }}>{t.name}</td>
              <td style={{ ...tdStyle, textAlign: 'right', fontWeight: t.value === t.default ? 400 : 600 }}>
                {formatThreshold(t, t.value)}
                {t.value !== t.default && <span style={{ marginLeft: 6, fontSize: 10.5, color: 'var(--color-warning)' }}>changed</span>}
              </td>
              <td style={{ ...tdStyle, textAlign: 'right', color: 'var(--color-text-secondary)' }}>{formatThreshold(t, t.default)}</td>
              <td style={{ ...tdStyle, color: 'var(--color-text-secondary)' }}>{t.meaning}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function WarnedRunsTable({ jobs }: { jobs: JobRow[] }) {
  return (
    <div style={{ overflowX: 'auto' }}>
      <table style={{ width: '100%', borderCollapse: 'collapse', minWidth: 640 }}>
        <thead>
          <tr>
            <th style={thStyle}>Tool</th>
            <th style={thStyle}>When</th>
            <th style={thStyle}>What the checks found</th>
          </tr>
        </thead>
        <tbody>
          {jobs.map((job) => (
            <tr key={job.id}>
              <td style={{ ...tdStyle, whiteSpace: 'nowrap', verticalAlign: 'top' }}>{job.label}</td>
              <td style={{ ...tdStyle, whiteSpace: 'nowrap', verticalAlign: 'top' }} title={new Date(job.started_at).toLocaleString()}>
                {relativeTime(job.started_at)}
              </td>
              <td style={tdStyle}>
                {parseDataWarning(job.data_warning).map((finding, index) => (
                  <div key={`${finding.code}-${index}`} style={{ marginBottom: 2 }}>
                    <span style={{ fontWeight: 600 }}>{findingLabel(finding.code)}:</span>{' '}
                    <span style={{ color: 'var(--color-text-secondary)' }}>{finding.message}</span>
                  </div>
                ))}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

interface DataChecksTabProps {
  active: boolean
}

/**
 * Admin → Data checks: the runs that finished with a data-check warning (newest first, with a count of which
 * findings come up most), and the limits the checks use. The warnings are the `data_warning` the job tracker keeps
 * for each run; the limits are read-only here and are set in configs/config.yaml (DATAOPS_THRESHOLDS).
 */
export default function DataChecksTab({ active }: DataChecksTabProps) {
  const [showAll, setShowAll] = useState(false)
  const runs = useAdminData(() => fetchJobs({ limit: 100, source: 'user', hasWarning: true }), active, 30_000)
  const limits = useAdminData(fetchDataThresholds, active, 0)

  // A backend without the filter returns every job, so keep only the ones that carry a warning.
  const warned = useMemo(() => (runs.data ?? []).filter((job) => !!job.data_warning), [runs.data])
  const counts = useMemo(() => countFindings(warned.map((job) => job.data_warning)), [warned])
  const shown = showAll ? warned : warned.slice(0, 15)

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      <Card
        title="Runs with data warnings"
        sub="User runs that finished, but where a data check found something worth a look"
        right={
          <button type="button" style={buttonStyle} onClick={runs.reload}>
            Refresh
          </button>
        }
      >
        {counts.length > 0 && (
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', margin: '0 0 12px' }}>
            {counts.map(({ code, count }) => (
              <span
                key={code}
                style={{
                  fontSize: 11.5,
                  padding: '3px 9px',
                  borderRadius: 999,
                  border: '1px solid var(--color-border)',
                  background: 'var(--color-surface)',
                }}
              >
                {findingLabel(code)} <strong>{count}</strong>
              </span>
            ))}
          </div>
        )}
        {runs.state === 'loading' && !runs.data && <EmptyNote>Loading runs…</EmptyNote>}
        {runs.state === 'error' && !runs.data && <EmptyNote>Could not load runs from the backend.</EmptyNote>}
        {runs.data && warned.length === 0 && <EmptyNote>No recent run has a data warning.</EmptyNote>}
        {warned.length > 0 && <WarnedRunsTable jobs={shown} />}
        {warned.length > 15 && (
          <div style={{ marginTop: 10 }}>
            <button type="button" style={buttonStyle} onClick={() => setShowAll((v) => !v)}>
              {showAll ? 'Show fewer' : `Show all ${warned.length}`}
            </button>
          </div>
        )}
      </Card>

      <Card title="Limits the checks use" sub="Read-only. Change a limit in configs/config.yaml under DATAOPS_THRESHOLDS, then restart the backend.">
        {limits.state === 'unavailable' && <EmptyNote>This backend has no /dataops/thresholds route.</EmptyNote>}
        {limits.state === 'loading' && !limits.data && <EmptyNote>Loading limits…</EmptyNote>}
        {limits.state === 'error' && !limits.data && <EmptyNote>Could not load the limits from the backend.</EmptyNote>}
        {limits.data && <ThresholdsTable thresholds={limits.data} />}
      </Card>
    </div>
  )
}
