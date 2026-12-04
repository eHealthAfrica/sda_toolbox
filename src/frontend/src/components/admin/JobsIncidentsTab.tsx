import { useMemo, useState } from 'react'
import { fetchIncidents, fetchJobs } from '../../api/client'
import type { JobRow, JobStatus } from '../../types/jobs'
import type { Incident } from '../../types/reliability'
import { formatMs, relativeTime, truncate } from '../../utils/reliability'
import IncidentList from '../reliability/IncidentList'
import {
  CategoryPill,
  Card,
  EmptyNote,
  Segmented,
  buttonStyle,
  monoStyle,
  tdStyle,
  thStyle,
} from '../reliability/reliabilityShared'
import { useAdminData } from './useAdminData'

type StatusFilter = 'all' | JobStatus

const FILTERS: { value: StatusFilter; label: string }[] = [
  { value: 'all', label: 'All' },
  { value: 'active', label: 'Running' },
  { value: 'completed', label: 'Completed' },
  { value: 'failed', label: 'Failed' },
]

const STATUS_COLOR: Record<JobStatus, { background: string; color: string }> = {
  active: { background: '#e7eefc', color: 'var(--color-primary)' },
  completed: { background: '#e9f8e9', color: '#0a7a0a' },
  failed: { background: '#fbe6e6', color: 'var(--color-critical)' },
}

function JobsTable({ jobs }: { jobs: JobRow[] }) {
  if (jobs.length === 0) return <EmptyNote>No jobs match this filter.</EmptyNote>
  return (
    <div style={{ overflowX: 'auto' }}>
      <table style={{ width: '100%', borderCollapse: 'collapse', minWidth: 640 }}>
        <thead>
          <tr>
            <th style={thStyle}>Tool</th>
            <th style={thStyle}>Status</th>
            <th style={thStyle}>Started</th>
            <th style={{ ...thStyle, textAlign: 'right' }}>Duration</th>
            <th style={thStyle}>Why it failed</th>
          </tr>
        </thead>
        <tbody>
          {jobs.map((job) => (
            <tr key={job.id}>
              <td style={tdStyle}>
                {job.label}
                {job.source === 'canary' && <span style={{ marginLeft: 6, fontSize: 10.5, color: 'var(--color-text-muted)' }}>canary</span>}
              </td>
              <td style={tdStyle}>
                <span className="job-status-pill" style={STATUS_COLOR[job.status]}>
                  {job.status === 'active' ? 'running' : job.status}
                </span>
              </td>
              <td style={tdStyle} title={new Date(job.started_at).toLocaleString()}>
                {relativeTime(job.started_at)}
              </td>
              <td style={{ ...tdStyle, textAlign: 'right' }}>{job.duration_ms === null ? '—' : formatMs(job.duration_ms)}</td>
              <td style={tdStyle}>
                {job.status === 'failed' ? (
                  <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                    {job.error_category && <CategoryPill category={job.error_category} />}
                    <span style={{ ...monoStyle, color: 'var(--color-text-secondary)' }}>
                      {truncate(job.error_detail ?? job.error ?? '', 90)}
                    </span>
                  </span>
                ) : (
                  '—'
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

interface JobsIncidentsTabProps {
  active: boolean
}

/** Admin → Jobs & incidents: every recent job (filterable by status) and the incident log, with the same
 *  acknowledge / resolve controls as the Reliability tab. */
export default function JobsIncidentsTab({ active }: JobsIncidentsTabProps) {
  const [filter, setFilter] = useState<StatusFilter>('all')

  const jobs = useAdminData(() => fetchJobs({ limit: 50, status: filter === 'all' ? undefined : filter, source: 'user' }), active, 20_000, filter)
  const incidentsData = useAdminData(() => fetchIncidents('all', 100), active, 30_000)
  // Keep local edits (acknowledge / resolve) visible at once, then let the next load replace them.
  const [edited, setEdited] = useState<Record<string, Incident>>({})

  // A backend without the status filter ignores it, so filter again here.
  const rows = useMemo(() => (jobs.data ?? []).filter((job) => filter === 'all' || job.status === filter), [jobs.data, filter])

  const incidents = useMemo(
    () => (incidentsData.data ?? []).map((i) => edited[i.id] ?? i),
    [incidentsData.data, edited],
  )
  const toolLabels = useMemo(() => {
    const labels: Record<string, string> = {}
    for (const job of jobs.data ?? []) labels[job.tool] = job.label
    return labels
  }, [jobs.data])

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      <Card
        title="Jobs"
        sub="Newest first, user runs only (canary runs are on the Canary & alerts tab)"
        right={
          <button type="button" style={buttonStyle} onClick={jobs.reload}>
            Refresh
          </button>
        }
      >
        <div style={{ margin: '0 0 12px' }}>
          <Segmented<StatusFilter> label="Job status" value={filter} options={FILTERS} onChange={setFilter} />
        </div>
        {jobs.state === 'loading' && !jobs.data && <EmptyNote>Loading jobs…</EmptyNote>}
        {jobs.state === 'error' && !jobs.data && <EmptyNote>Could not load jobs from the backend.</EmptyNote>}
        {jobs.data && <JobsTable jobs={rows} />}
      </Card>

      <Card title="Incidents" sub="Opened automatically on a counted failure; resolved after two clean runs or by hand">
        {incidentsData.state === 'unavailable' ? (
          <EmptyNote>This backend has no /incidents route.</EmptyNote>
        ) : incidentsData.state === 'error' && !incidentsData.data ? (
          <EmptyNote>Could not load incidents from the backend.</EmptyNote>
        ) : (
          <IncidentList
            incidents={incidents}
            toolLabels={toolLabels}
            onChanged={(updated) => {
              setEdited((prev) => ({ ...prev, [updated.id]: updated }))
              incidentsData.reload()
            }}
          />
        )}
      </Card>
    </div>
  )
}
